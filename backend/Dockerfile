# syntax=docker/dockerfile:1
FROM python:3.12-slim
WORKDIR /app

# OCR fallback (Tesseract: English, Nepali, Hindi) + LibreOffice for legacy .doc/.ppt/.xls files
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-nep tesseract-ocr-hin \
        libreoffice-writer libreoffice-calc libreoffice-impress \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --retries 10 --timeout 120 -r requirements.txt
COPY . .
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]