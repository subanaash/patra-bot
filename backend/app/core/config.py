from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    google_api_key: str = ""
    database_url: str = "postgresql://patra:patra@localhost:5432/patra"
    reader_secret: str = "dev-only-change-me"
    # True (default): the server applies pending database migrations when it starts.
    # Production: set AUTO_MIGRATE=false and run `python -m app.core.migrate` as a release step;
    # the server then refuses to start if migrations are pending.
    auto_migrate: bool = True
    embedding_dim: int = 768
    reply_languages: str = "English, Nepali, Hindi"

    gemini_model: str = "gemini-3.5-flash-lite"
    embedding_model: str = "models/gemini-embedding-001"
    pollinations_api_key: str = ""

    # Image generation (Gemini image model). Needs a Google AI Studio project with billing enabled:
    # the free tier has no image quota. Set IMAGE_ENABLED=false to switch the feature off.
    image_enabled: bool = True
    image_max_per_message: int = 1
    image_timeout_seconds: int = 90

    # OCR (reads text from images, scanned PDFs and pictures inside documents). Uses Gemini vision,
    # with Tesseract as an optional fallback. Set OCR_ENABLED=false to switch it off.
    ocr_enabled: bool = True
    ocr_max_pages: int = 40            # max scanned PDF pages / TIFF frames read per file
    ocr_min_chars: int = 25            # a PDF page with fewer characters than this is treated as scanned
    ocr_max_images: int = 20           # max pictures read inside one DOCX / PPTX / email
    ocr_workers: int = 4               # parallel OCR requests (lower this on the free Gemini tier)
    convert_timeout_seconds: int = 90  # LibreOffice conversion limit for DOC / PPT / XLS files

    # Low temperature = fewer invented facts. Raise to 0.5-0.7 only if you want more creative writing.
    temperature: float = 0.2
    # Code and long answers need room (it used to be 2048, which cut answers off).
    max_output_tokens: int = 8192

    agent_max_delegations: int = 4
    agent_reflection: bool = True      # critic step that checks the answer before it is sent
    agent_max_tool_rounds: int = 5     # max think -> act cycles per question
    agent_max_revisions: int = 1       # how many times the critic may send the answer back
    agent_history_window: int = 24     # messages shown to the model each step
    agent_history_messages: int = 20   # messages taken from the client's chat history per request

    chunk_size: int = 1000
    chunk_overlap: int = 150
    retrieval_k: int = 6
    # Cosine similarity below this is treated as "not relevant" (workspace-wide search only).
    # Tune it with your own documents: set MIN_RELEVANCE_SCORE in .env.
    min_relevance_score: float = 0.3

    # ---- Scheduled agents, email and calendar ----------------------------------------------------
    scheduler_enabled: bool = True          # SCHEDULER_ENABLED=false on every instance except one if you scale out
    scheduler_poll_seconds: int = 30        # how often the server looks for due tasks
    scheduler_max_concurrent: int = 2       # tasks running at the same moment (each one uses Gemini quota)
    scheduler_lock_minutes: int = 15        # a crashed run is picked up again after this long
    scheduler_task_timeout_seconds: int = 300
    schedule_max_per_user: int = 20         # active + paused tasks per person
    default_timezone: str = "Asia/Kathmandu"
    action_expiry_hours: int = 72           # a prepared email/event nobody approved expires after this
    email_max_recipients: int = 10
    email_max_per_run: int = 5

    # Google OAuth (Google Cloud Console -> APIs & Services -> Credentials -> OAuth client, "Web application").
    # Enable the Gmail API and the Google Calendar API in that project.
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/integrations/google/callback"
    frontend_url: str = "http://localhost:5173"   # where the browser returns after connecting Google
    # Encrypts the stored Google refresh tokens. Generate one with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    token_encryption_key: str = ""

    # ---- Prompt-injection protection (see app/core/prompt_guard.py) ---------------------------------
    injection_protection: bool = True   # master switch. INJECTION_PROTECTION=false turns every protection below off
    injection_redact: bool = True       # remove instruction-like text found inside documents / data (false = wrap and report only)
    injection_block_actions_when_tainted: bool = True   # no scheduling / cancelling after outside data was read in the same request
    injection_strict_auto_approve: bool = True          # after outside data was read, a scheduled task only auto-approves mail to its owner
    injection_audit: bool = True        # write detections to audit_logs ("security.prompt_injection")

    app_name: str = "Patra Bot"
    app_env: str = "development"   

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    rate_limit_general: int = 120
    rate_limit_chat: int = 20      # each chat uses Gemini quota, so keep this low on the free tier
    rate_limit_mcp: int = 60
    rate_limit_register: int = 5   # sign-ups per minute, per IP
    rate_limit_enabled: bool = True
    rate_limit_upload: int = 20         # uploads / image / speech requests per minute, per key
    rate_limit_chat_hour: int = 200     # chats per hour, per key (second window on top of rate_limit_chat)
    rate_limit_ip_general: int = 600    # every request from one IP per minute, whatever key it sends
    rate_limit_auth_failures: int = 10  # failed sign-ins (401) per IP in 5 minutes before a lockout
    rate_limit_lockout_seconds: int = 300
    # How many reverse proxies (nginx, a load balancer...) sit in front of the app. 0 = none: the connecting
    # address is the client. Only then is X-Forwarded-For believed, counted from the right.
    trusted_proxy_count: int = 0

    # ---- SQL safety (see app/core/sql_guard.py and app/services/sql_service.py) --------------------------
    sql_statement_timeout_ms: int = 5000
    sql_max_plan_cost: float = 1_000_000   # the planner's cost estimate; a bigger query is refused before it runs
    sql_audit_queries: bool = True          # every spreadsheet query (and every blocked one) goes to audit_logs

    # ---- Audit log -----------------------------------------------------------------------------------
    audit_enabled: bool = True

    # Self-service company sign-up (POST /api/auth/register). Set REGISTRATION_OPEN=false for a closed deployment.
    registration_open: bool = True

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in ("production", "prod")

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def cors_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )


settings = Settings()