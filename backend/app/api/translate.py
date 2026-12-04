import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, model_validator

from app.core.security import Principal, current_user
from app.core.validation import LanguageCode, LanguageOrAuto, block
from app.services.ai_service import translate_text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/translate", tags=["Translate"])


class TranslateRequest(BaseModel):
    text: block(1, 20000)
    source: LanguageOrAuto = "auto"       # en | ne | hi | auto
    target: LanguageCode                  # en | ne | hi  (language names and "ne-NP" style codes are accepted)

    @model_validator(mode="after")
    def _different_languages(self):
        if self.source == self.target:
            raise ValueError("The source and target languages must be different.")
        return self


@router.post("")
async def translate(request: TranslateRequest, user: Principal = Depends(current_user)):
    try:
        return {"translation": await translate_text(request.text, request.source, request.target)}
    except Exception as exc:
        logger.exception("Translation failed")
        raise HTTPException(status_code=500, detail="Translation failed. Please try again.") from exc