from dataclasses import dataclass, field

from app.core.prompt_guard import RunGuard
from app.core.security import Principal


@dataclass(frozen=True)
class ScheduledInfo:
    """Set only when the agent is running a scheduled task (not a normal chat)."""
    task_id: str
    auto_approve: bool = False
    allowed_recipients: list[str] = field(default_factory=list)


@dataclass
class SkillContext:
    user: Principal
    workspace_id: str
    document_ids: list[str]
    run_id: str | None
    table: dict | None = None
    report: str | None = None
    images: list[dict] = field(default_factory=list)
    log_extra: dict = field(default_factory=dict)
    used: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)   # passages found this turn, numbered from 1
    source: str = "chat"                                 # "chat" or "scheduled"
    task: ScheduledInfo | None = None                    # the scheduled task being run, if any
    actions: list[dict] = field(default_factory=list)    # emails / events prepared this turn
    guard: RunGuard = field(default_factory=RunGuard)    # prompt-injection state for this run

    def add_source(self, hit: dict) -> int:
        """Registers a retrieved passage and returns its citation number (same passage = same number)."""
        for s in self.sources:
            if s["chunk_id"] == hit["chunk_id"]:
                return s["n"]
        n = len(self.sources) + 1
        self.sources.append({
            "n": n,
            "chunk_id": hit["chunk_id"],
            "document_id": hit["document_id"],
            "filename": hit["filename"],
            "page": hit["page"],
            "snippet": hit["text"][:300],
        })
        return n