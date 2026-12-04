"""Connect and disconnect the user's Google account (Gmail send + Calendar)."""
import asyncio
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from app.core import crypto
from app.core.config import settings
from app.core.security import Principal, current_user
from app.repositories import schedules as repo
from app.services import google_service

router = APIRouter(prefix="/api/integrations", tags=["Integrations"])


def _need(user: Principal) -> None:
    if not user.can("schedule"):
        raise HTTPException(status_code=403, detail="Your account role does not allow this.")


def _back(result: str, message: str = "") -> RedirectResponse:
    query = {"google": result}
    if message:
        query["message"] = message[:200]
    return RedirectResponse(f"{settings.frontend_url.rstrip('/')}/?{urlencode(query)}")


@router.get("/google")
async def google_status(user: Principal = Depends(current_user)):
    _need(user)
    conn = await run_in_threadpool(repo.get_connection, user.id)
    return {
        "configured": settings.google_configured,
        "connected": bool(conn),
        "email": conn["google_email"] if conn else None,
        "scopes": conn["scopes"].split() if conn else [],
    }


@router.post("/google/connect")
async def google_connect(user: Principal = Depends(current_user)):
    """Returns the Google sign-in URL. The browser then goes there."""
    _need(user)
    try:
        state = crypto.sign_state({"user_id": user.id})
        return {"url": google_service.auth_url(state)}
    except google_service.GoogleError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.get("/google/callback")
async def google_callback(code: str = Query(default="", max_length=2048), state: str = Query(default="", max_length=4096),
                          error: str = Query(default="", max_length=512)):
    """Google sends the browser back here. No login header is possible, so the signed state tells us who it is."""
    if error:
        return _back("error", error)
    data = crypto.read_state(state)
    if not data or not code:
        return _back("error", "The sign-in link expired. Please try again.")
    try:
        result = await google_service.exchange_code(code)
        if not result["refresh_token"]:
            return _back("error", "Google did not give long-term access. Remove Patra Bot in your Google account and try again.")
        await asyncio.to_thread(
            repo.save_connection, data["user_id"], result["email"],
            crypto.encrypt(result["refresh_token"]), result["scopes"],
        )
    except google_service.GoogleError as exc:
        return _back("error", str(exc))
    return _back("connected")


@router.delete("/google")
async def google_disconnect(user: Principal = Depends(current_user)):
    _need(user)
    conn = await run_in_threadpool(repo.get_connection, user.id)
    if conn:
        await google_service.revoke(crypto.decrypt(conn["refresh_token_enc"]))
        await run_in_threadpool(repo.delete_connection, user.id)
    return {"connected": False}