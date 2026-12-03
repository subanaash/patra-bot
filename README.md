# Patra Bot

A multilingual document intelligence platform. Upload documents, ask questions about them in **English, Nepali or Hindi**, and get answers with sources.

## Features

- **Chat with your documents**: answers are grounded in your files (RAG with pgvector), powered by Google Gemini
- **Many file types**: PDF, DOCX, PPTX, XLSX, RTF, images, and legacy DOC/PPT/XLS
- **OCR** for scanned pages and images (Tesseract: English, Nepali, Hindi)
- **Translate** and **compare** documents
- **Reports** and **image generation**
- **Workspaces, departments and roles** with admin controls
- **Scheduled agents** and Google integration (email and calendar actions that need your approval)

## Tech stack

| Part | Technology |
|---|---|
| Frontend | React 19, Vite, Tailwind CSS 4 |
| Backend | Python 3.12, FastAPI, LangGraph, LangChain |
| Database | PostgreSQL 17 with pgvector |
| AI | Google Gemini (chat and embeddings) |

## Project structure

```
patra-bot/
├── backend/            FastAPI app (app/api, app/services, app/agent, app/core, app/sql)
├── frontend/           React app (src/pages, src/components)
├── docker-compose.yml  Database + backend
└── storage/            Uploaded files (created at runtime)
```

## Requirements

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- [Node.js](https://nodejs.org/) 18 or newer
- A Google Gemini API key

## Setup

### 1. Environment file

The backend reads its settings from `backend/.env`. It is already included in this repository. If you need to create it yourself, copy `backend/.env.example` to `backend/.env` and fill in your own values.

| Variable | What it is |
|---|---|
| `GOOGLE_API_KEY` | Gemini API key (required) |
| `GEMINI_MODEL` | Chat model, e.g. `gemini-2.5-flash` |
| `EMBEDDING_MODEL` | Embedding model |
| `DATABASE_URL` | PostgreSQL connection string |
| `READER_SECRET` | Secret used by the app (change it in production) |
| `POLLINATIONS_API_KEY` | Key for image generation |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | Google sign-in / integration |
| `TOKEN_ENCRYPTION_KEY` | Encrypts stored Google tokens |
| `FRONTEND_URL` | Where the browser returns after connecting Google |

### 2. Start the backend and database

From the project root:

```bash
docker compose up --build
```

- Backend API: http://localhost:8000
- API docs: http://localhost:8000/docs
- Database tables are created automatically on first start.

### 3. Start the frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. The frontend sends `/api` requests to the backend on port 8000.

### 4. Create the first user

Create an organization and its owner from the command line:

```bash
docker compose exec backend python -m app.scripts.manage create-organization --name "My Org" --owner-email you@example.com --owner-name "Your Name"
```

Other commands (`create-department`, `create-user`, `list-users`) are described at the top of `backend/app/scripts/manage.py`.

## Running without Docker (optional)

You still need a PostgreSQL database with the pgvector extension (the Docker `db` service is the easiest way: `docker compose up db`).

```bash
cd backend
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
uvicorn app.main:app --reload
```

For OCR and old Office formats you also need Tesseract and LibreOffice installed on your machine. The Docker image already includes them.

## Database migrations

The schema lives in numbered SQL files in `backend/app/sql/migrations/` and is applied automatically on startup. See [`backend/docs/MIGRATIONS.md`](backend/docs/MIGRATIONS.md) for details.

## Troubleshooting

- **"Check that the backend (port 8000) is running"**: start `docker compose up` first.
- **Port 5433 already in use**: change the database port mapping in `docker-compose.yml`.
- **Slow or failing answers**: check that `GOOGLE_API_KEY` is valid and has free quota left.

