"""Nepali voice: speech-to-text and text-to-speech through Gemini.

Why server side: the browser's built-in recogniser (Web Speech API) is missing in Firefox/Safari and weak for
Nepali in Chrome, and most devices have no Nepali text-to-speech voice. Gemini understands Nepali audio and
can speak Devanagari text.

All functions are blocking: call them from a worker thread (the API route does).
"""
import io
import logging
import re
import wave

from app.core.config import settings
from app.services.text_utils import normalise_text

logger = logging.getLogger(__name__)

_client = None

LANG_NAMES = {
    "ne": "Nepali (Devanagari script)",
    "hi": "Hindi (Devanagari script)",
    "en": "English",
}

# Gemini TTS returns raw 16-bit mono PCM at 24 kHz
TTS_RATE = 24000

AUDIO_MIME = {
    "audio/wav": "audio/wav", "audio/x-wav": "audio/wav", "audio/wave": "audio/wav",
    "audio/mpeg": "audio/mp3", "audio/mp3": "audio/mp3",
    "audio/ogg": "audio/ogg", "audio/flac": "audio/flac", "audio/aac": "audio/aac",
    "audio/aiff": "audio/aiff", "audio/webm": "audio/webm", "audio/mp4": "audio/mp4",
}


class VoiceError(Exception):
    """A problem to show the user (bad audio, quota, feature off ...)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _genai():
    global _client
    if _client is None:
        from google import genai  # installed with langchain-google-genai

        _client = genai.Client(api_key=settings.google_api_key)
    return _client


def _short_lang(lang: str) -> str:
    code = (lang or "ne").lower().replace("_", "-").split("-")[0]
    return code if code in LANG_NAMES else "ne"


def plain_text(text: str) -> str:
    """Markdown -> text that sounds natural when spoken."""
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\*\*?([^*]+)\*\*?", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.M)
    text = text.replace("|", " ")
    text = re.sub(r"-{3,}", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


# --------------------------------------------------------------------------
# Speech to text
# --------------------------------------------------------------------------
def transcribe(audio: bytes, mime: str, lang: str = "ne") -> str:
    """Words spoken in a recording, as text ("" if nobody spoke)."""
    if not settings.voice_enabled:
        raise VoiceError("Voice is switched off on this server.", 503)
    if not audio:
        raise VoiceError("The recording is empty.")

    from google.genai import types

    base_mime = AUDIO_MIME.get((mime or "").split(";")[0].strip().lower(), "audio/wav")
    code = lang.lower().split("-")[0] if lang and lang != "auto" else "auto"
    spoken = LANG_NAMES.get(code, "Nepali, Hindi or English")
    prompt = (
        f"Transcribe this audio recording. The speaker is most likely speaking {spoken}; "
        "it may also mix in English words.\n"
        "Rules:\n"
        "- Write Nepali and Hindi in Devanagari Unicode. NEVER transliterate into Latin letters and NEVER translate.\n"
        "- Write English words in English (Latin letters).\n"
        "- Write the words exactly as spoken, with natural punctuation (use । at the end of Nepali sentences).\n"
        "- Output ONLY the transcript, no quotes, labels or explanations.\n"
        "- If there is no speech or it is not understandable, reply with exactly: NO_SPEECH"
    )
    try:
        response = _genai().models.generate_content(
            model=settings.stt_model,
            contents=[types.Part.from_bytes(data=audio, mime_type=base_mime), prompt],
            config=types.GenerateContentConfig(temperature=0.0),
        )
    except Exception as exc:
        logger.exception("Transcription failed")
        raise VoiceError("Could not understand the recording right now. Please try again.", 502) from exc

    text = normalise_text((response.text or "").strip())
    if not text or text.strip(" .।").upper() == "NO_SPEECH":
        return ""
    return text


# --------------------------------------------------------------------------
# Text to speech
# --------------------------------------------------------------------------
def pcm_to_wav(pcm: bytes, rate: int = TTS_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def speak(text: str, lang: str = "ne") -> bytes:
    """WAV audio of `text` read aloud."""
    if not settings.voice_enabled:
        raise VoiceError("Voice is switched off on this server.", 503)

    text = plain_text(text)
    if not text:
        raise VoiceError("There is nothing to read.")
    if len(text) > settings.tts_max_chars:
        raise VoiceError(f"Text is too long to read in one go (max {settings.tts_max_chars} characters).", 413)

    from google.genai import types

    code = _short_lang(lang)
    # Gemini TTS follows the language of the text; the instruction keeps the accent right for Devanagari.
    style = {
        "ne": "Read this aloud in clear, natural Nepali, at a calm pace: ",
        "hi": "Read this aloud in clear, natural Hindi, at a calm pace: ",
        "en": "Read this aloud clearly and naturally: ",
    }[code]
    try:
        response = _genai().models.generate_content(
            model=settings.tts_model,
            contents=style + text,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=settings.tts_voice)
                    )
                ),
            ),
        )
        pcm = response.candidates[0].content.parts[0].inline_data.data
    except Exception as exc:
        logger.exception("Text-to-speech failed")
        raise VoiceError("Could not read this aloud right now.", 502) from exc

    if not pcm:
        raise VoiceError("Could not read this aloud right now.", 502)
    return pcm_to_wav(pcm)