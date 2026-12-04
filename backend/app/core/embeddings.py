from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.core.config import settings

if not settings.google_api_key:
    raise RuntimeError("GOOGLE_API_KEY is missing. Add it to backend/.env")

embeddings = GoogleGenerativeAIEmbeddings(
    model=settings.embedding_model,
    google_api_key=settings.google_api_key,
    output_dimensionality=settings.embedding_dim,
)