"""Free image generation with Pollinations (FLUX model).

Works without a key (may add a watermark). With POLLINATIONS_API_KEY set, it uses your free account key.
Blocking calls: run them in a thread (the image skill already does this).
"""
import io
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

from app.core.config import settings

logger = logging.getLogger(__name__)

ASPECT_RATIOS = {"1:1", "16:9", "9:16", "4:3", "3:4"}
ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp"}

ENDPOINT_FREE = "https://image.pollinations.ai/prompt/"
ENDPOINT_KEY = "https://gen.pollinations.ai/image/"

# ratio -> (width, height). Multiples of 64 work best with FLUX.
SIZES = {
    "1:1": (1024, 1024),
    "16:9": (1280, 704),
    "9:16": (704, 1280),
    "4:3": (1152, 896),
    "3:4": (896, 1152),
}

TRIES = 3
WAIT_BETWEEN_TRIES = 16  # the free tier allows about one image every 15 seconds


class ImageError(Exception):
    """A problem the user can be told about in plain words."""


def _fetch(prompt: str, width: int, height: int) -> bytes:
    query = urllib.parse.urlencode(
        {
            "width": width,
            "height": height,
            "model": "flux",
            "nologo": "true",
            "private": "true",
            "enhance": "true",
        }
    )
    headers = {"User-Agent": "PatraBot/1.0"}
    base = ENDPOINT_FREE
    if settings.pollinations_api_key:
        base = ENDPOINT_KEY
        headers["Authorization"] = f"Bearer {settings.pollinations_api_key}"
    url = f"{base}{urllib.parse.quote(prompt.strip(), safe='')}?{query}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=settings.image_timeout_seconds) as response:
        return response.read()


def generate(prompt: str, aspect_ratio: str = "1:1") -> tuple[bytes, str]:
    """Returns (image bytes, mime type). Raises ImageError with a user-friendly message."""
    ratio = aspect_ratio if aspect_ratio in ASPECT_RATIOS else "1:1"
    width, height = SIZES[ratio]
    if len(prompt) > 1500:
        prompt = prompt[:1500]

    last_problem = ""
    for attempt in range(TRIES):
        try:
            data = _fetch(prompt, width, height)
            image = Image.open(io.BytesIO(data))
            image.verify()
            mime = Image.MIME.get(image.format or "", "")
            if mime in ALLOWED_MIME:
                return data, mime
            last_problem = f"unexpected format {image.format}"
        except urllib.error.HTTPError as exc:
            last_problem = f"http {exc.code}"
            logger.warning("Image generation HTTP error: %s", exc)
        except TimeoutError as exc:
            last_problem = "timeout"
            logger.warning("Image generation timed out: %s", exc)
        except Exception as exc:  # network problem, or the reply was not an image
            last_problem = str(exc)
            logger.warning("Image generation failed: %s", exc)
        if attempt < TRIES - 1:
            time.sleep(WAIT_BETWEEN_TRIES)

    if "429" in last_problem:
        raise ImageError("The free image service is busy right now. Please try again in a minute.")
    if "timeout" in last_problem:
        raise ImageError("Image generation took too long. Please try again.")
    raise ImageError("The image service could not create the image right now.")