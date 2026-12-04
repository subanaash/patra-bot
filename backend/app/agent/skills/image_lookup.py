"""Lets the agent look at images stored in the Images library, by file name.

Chat only sends the model the pictures attached to the current message. These two skills let it
fetch a library image on demand: list_images shows what exists, view_image loads one and asks the
vision model about it. The answer comes back as text, so it works with any tool-calling setup.
"""
import asyncio
import base64
import logging

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from app.agent.harness.registry import skill
from app.agent.harness.utils import text
from app.core.llm import llm
from app.repositories import images as images_repo

logger = logging.getLogger(__name__)

MAX_BYTES = 8 * 1024 * 1024


class NoArgs(BaseModel):
    pass


class ViewArgs(BaseModel):
    name: str = Field(description="File name (for example image2.png) or id of an image in the Images library.")
    question: str = Field(
        default="Describe this image in detail.",
        description="What to find out about the image. Use the user's own question.",
    )


@skill("list_images", "List the images in the user's Images library (uploaded and generated) with their names and ids.", NoArgs)
async def list_images(ctx, args):
    rows = await asyncio.to_thread(images_repo.list_images, ctx.user, ctx.workspace_id)
    if not rows:
        return "The Images library is empty."
    return "\n".join(f'{r["id"]} | {r["kind"]} | {(r["label"] or "")[:80]}' for r in rows[:50])


@skill(
    "view_image",
    "Look at one image from the Images library by file name or id and answer a question about it. "
    "Use it when the user mentions an image (such as image2.png) that is not attached to this message.",
    ViewArgs,
)
async def view_image(ctx, args):
    if not ctx.workspace_id:
        return "Images are only available in the Patra Bot chat."
    rows = await asyncio.to_thread(images_repo.find_uploads, ctx.user, ctx.workspace_id, args.name)
    if not rows:
        return f'No uploaded image matches "{args.name}". Call list_images to see the available names.'
    row = rows[0]
    data = bytes(row["data"])
    if len(data) > MAX_BYTES:
        return f'{row["filename"]} is too large to analyze.'
    b64 = base64.b64encode(data).decode()
    message = HumanMessage(content=[
        {"type": "text", "text": args.question},
        {"type": "image_url", "image_url": {"url": f"data:{row['mime']};base64,{b64}"}},
    ])
    reply = await llm.ainvoke([message])
    others = f" ({len(rows) - 1} other file(s) also matched; this is the newest.)" if len(rows) > 1 else ""
    return f'{row["filename"]}{others}: {text(reply.content)}'