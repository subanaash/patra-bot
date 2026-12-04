import asyncio
import logging

from pydantic import BaseModel, Field

from app.agent.harness.registry import skill
from app.core.config import settings
from app.repositories import images as images_repo
from app.services import image_service

logger = logging.getLogger(__name__)


class ImageArgs(BaseModel):
    prompt: str = Field(
        description=(
            "A detailed description of the image, in English: the subject, style (photo, watercolor, flat "
            "illustration, 3D...), colors, lighting and composition. Include any exact text that must appear in it."
        )
    )
    aspect_ratio: str = Field(default="1:1", description="One of 1:1, 16:9, 9:16, 4:3 or 3:4.")


@skill(
    "generate_image",
    "Create a new image (picture, illustration, logo, poster, artwork) from a text description. "
    "The image is shown to the user automatically.",
    ImageArgs,
)
async def generate_image(ctx, args):
    logger.info("generate_image called: ratio=%s prompt=%s", args.aspect_ratio, args.prompt[:120])
    if not ctx.workspace_id:  # called through the MCP server, which cannot show images
        logger.warning("generate_image: no workspace_id")
        return "Image generation is only available in the Patra Bot chat."
    if len(ctx.images) >= settings.image_max_per_message:
        return "The image limit for one message was reached. Tell the user to ask again for more images."
    try:
        data, mime = await asyncio.to_thread(image_service.generate, args.prompt, args.aspect_ratio)
    except image_service.ImageError as exc:
        logger.warning("generate_image failed: %s", exc)
        return f"The image was NOT created. Reason: {exc}"
    except Exception:
        logger.exception("generate_image crashed")
        return "The image was NOT created because of an unexpected error."
    image_id = await asyncio.to_thread(
        images_repo.save_image, ctx.user, ctx.run_id, args.prompt, mime, data, ctx.workspace_id
    )
    logger.info("generate_image saved: id=%s mime=%s bytes=%s", image_id, mime, len(data))
    ctx.images.append({"id": image_id, "prompt": args.prompt[:500]})
    return "The image was created and is shown to the user automatically under your message."