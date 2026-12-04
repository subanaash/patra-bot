from langchain_google_genai import ChatGoogleGenerativeAI

from app.core.config import settings

if not settings.google_api_key:
    raise RuntimeError("GOOGLE_API_KEY is missing. Add it to backend/.env")

llm = ChatGoogleGenerativeAI(
    model=settings.gemini_model,
    google_api_key=settings.google_api_key,
    temperature=settings.temperature,
    max_output_tokens=settings.max_output_tokens,
    max_retries=1,
)