"""Nepali voice endpoints: speech-to-text and text-to-speech."""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from starlette.responses import Response

from app.core.config import settings
from app.core.security import Principal, current_user
from app.core.validation import LANG_FORM_PATTERN, block
from app.services import speech_service
from app.services.speech_service import VoiceError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/speech", tags=["Speech"])

# Browsers label recordings as audio/webm, audio/ogg, audio/mp4 ... (Safari/Chrome sometimes video/webm or nothing)
_OTHER_AUDIO_TYPES = {"video/webm", "video/mp4", "application/ogg", "application/octet-stream"}


def _is_audio(content_type: str | None) -> bool:
    kind = (content_type or "").split(";")[0].strip().lower()
    return not kind or kind.startswith("audio/") or kind in _OTHER_AUDIO_TYPES


@router.get("/status")
async def status(user: Principal = Depends(current_user)):
    """Lets the browser know whether server-side voice is available."""
    return {"enabled": settings.voice_enabled and bool(settings.google_api_key), "max_chars": settings.tts_max_chars}


@router.post("/transcribe")
async def transcribe(
    audio: UploadFile = File(...),
    lang: Annotated[str, Form(max_length=20, pattern=LANG_FORM_PATTERN)] = "ne",
    user: Principal = Depends(current_user),
):
    if not _is_audio(audio.content_type):
        raise HTTPException(status_code=415, detail="Please send an audio recording.")
    limit = settings.voice_max_audio_mb * 1024 * 1024
    data = await audio.read(limit + 1)
    if not data:
        raise HTTPException(status_code=400, detail="The recording is empty.")
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"Recording is too large (max {settings.voice_max_audio_mb} MB).")
    try:
        text = await run_in_threadpool(speech_service.transcribe, data, audio.content_type or "audio/wav", lang)
    except VoiceError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    return {"text": text}


class SpeakRequest(BaseModel):
    text: block(1, 5000)
    lang: str = Field(default="ne", max_length=20, pattern=LANG_FORM_PATTERN)


@router.post("/speak")
async def speak(request: SpeakRequest, user: Principal = Depends(current_user)):
    try:
        wav = await run_in_threadpool(speech_service.speak, request.text, request.lang)
    except VoiceError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    return Response(content=wav, media_type="audio/wav", headers={"Cache-Control": "private, max-age=3600"})