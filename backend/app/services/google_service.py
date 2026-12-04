"""Talks to Google: OAuth, Gmail (send) and Google Calendar (create / list events).

Uses Google's REST APIs directly with httpx, so no extra Google libraries are needed.
Scopes are kept as narrow as possible:
  gmail.send        send email only (cannot read the inbox)
  calendar.events   create and read events (cannot change calendar settings)
"""
import asyncio
import base64
import logging
from datetime import datetime
from email.message import EmailMessage
from urllib.parse import urlencode

import httpx

from app.core import crypto
from app.core.config import settings
from app.repositories import schedules as repo

logger = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
CALENDAR_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

SCOPE_EMAIL = "https://www.googleapis.com/auth/gmail.send"
SCOPE_CALENDAR = "https://www.googleapis.com/auth/calendar.events"
SCOPES = ["openid", "email", SCOPE_EMAIL, SCOPE_CALENDAR]

_TIMEOUT = httpx.Timeout(20.0)


class GoogleError(Exception):
    """Something the user can be told about as is."""


class NotConnected(GoogleError):
    pass


def _api_message(response: httpx.Response) -> str:
    try:
        body = response.json()
        err = body.get("error")
        if isinstance(err, dict):
            return err.get("message") or str(err)
        return body.get("error_description") or str(err or body)
    except Exception:
        return response.text[:200]


# ---- OAuth ---------------------------------------------------------------------------------


def auth_url(state: str) -> str:
    if not settings.google_configured:
        raise GoogleError("Google sign-in is not set up on this server (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET).")
    return AUTH_URL + "?" + urlencode({
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",        # gives us a refresh token
        "prompt": "consent",             # makes Google return the refresh token every time
        "include_granted_scopes": "true",
        "state": state,
    })


async def exchange_code(code: str) -> dict:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post(TOKEN_URL, data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": settings.google_redirect_uri,
            "grant_type": "authorization_code",
        })
        if r.status_code != 200:
            raise GoogleError("Google did not accept the sign-in: " + _api_message(r))
        tokens = r.json()
        info = await client.get(USERINFO_URL, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        if info.status_code != 200:
            raise GoogleError("Could not read the Google account's email address.")
    return {
        "refresh_token": tokens.get("refresh_token"),
        "scopes": tokens.get("scope", ""),
        "email": info.json().get("email", ""),
    }


async def revoke(refresh_token: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            await client.post(REVOKE_URL, data={"token": refresh_token})
    except Exception:
        logger.warning("Could not revoke the Google token (it is deleted here anyway).")


async def _access_token(user_id: str, need_scope: str | None = None) -> str:
    conn = await asyncio.to_thread(repo.get_connection, user_id)
    if not conn:
        raise NotConnected("Google is not connected. Connect your Google account first (Settings > Integrations).")
    if need_scope and need_scope not in conn["scopes"].split():
        raise GoogleError("You did not allow this when connecting Google. Disconnect and connect again, and tick every box.")
    refresh = crypto.decrypt(conn["refresh_token_enc"])
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post(TOKEN_URL, data={
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        })
    if r.status_code != 200:
        if r.json().get("error") == "invalid_grant":   # the user removed access in their Google account
            await asyncio.to_thread(repo.delete_connection, user_id)
            raise NotConnected("Google access was removed. Connect your Google account again.")
        raise GoogleError("Could not reach Google: " + _api_message(r))
    return r.json()["access_token"]


# ---- Gmail ---------------------------------------------------------------------------------


async def send_email(user_id: str, *, to: list[str], subject: str, body: str, cc: list[str] | None = None) -> dict:
    token = await _access_token(user_id, SCOPE_EMAIL)
    msg = EmailMessage()
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post(GMAIL_SEND_URL, json={"raw": raw}, headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        raise GoogleError("Gmail refused the email: " + _api_message(r))
    return {"message_id": r.json().get("id"), "to": to}


# ---- Calendar ------------------------------------------------------------------------------


async def create_event(user_id: str, payload: dict) -> dict:
    token = await _access_token(user_id, SCOPE_CALENDAR)
    tz = payload["timezone"]
    body = {
        "summary": payload["title"],
        "start": {"dateTime": payload["start"], "timeZone": tz},
        "end": {"dateTime": payload["end"], "timeZone": tz},
    }
    if payload.get("description"):
        body["description"] = payload["description"]
    if payload.get("location"):
        body["location"] = payload["location"]
    if payload.get("attendees"):
        body["attendees"] = [{"email": a} for a in payload["attendees"]]
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post(
            CALENDAR_EVENTS_URL, json=body, headers={"Authorization": f"Bearer {token}"},
            params={"sendUpdates": "all" if payload.get("attendees") else "none"},
        )
    if r.status_code >= 400:
        raise GoogleError("Google Calendar refused the event: " + _api_message(r))
    data = r.json()
    return {"event_id": data.get("id"), "link": data.get("htmlLink")}


async def list_events(user_id: str, time_min: datetime, time_max: datetime, limit: int = 20) -> list[dict]:
    """time_min / time_max are timezone-aware datetimes."""
    token = await _access_token(user_id, SCOPE_CALENDAR)
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.get(
            CALENDAR_EVENTS_URL, headers={"Authorization": f"Bearer {token}"},
            params={
                "timeMin": time_min.isoformat(), "timeMax": time_max.isoformat(),
                "singleEvents": "true", "orderBy": "startTime", "maxResults": min(max(limit, 1), 50),
            },
        )
    if r.status_code >= 400:
        raise GoogleError("Google Calendar refused the request: " + _api_message(r))
    events = []
    for item in r.json().get("items", []):
        start = item.get("start", {})
        end = item.get("end", {})
        events.append({
            "title": item.get("summary", "(no title)"),
            "start": start.get("dateTime") or start.get("date"),
            "end": end.get("dateTime") or end.get("date"),
            "location": item.get("location", ""),
        })
    return events