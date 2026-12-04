"""Each organization's profile (name, rules, allowed skills, record templates), cached in memory per organization."""
import threading

from app.repositories import organization as repo

_lock = threading.Lock()
_cache: dict[str, dict] = {}


def get_organization(organization_id: str) -> dict:
    """Returns that organization's profile; reads the database only on the first call after startup or a change."""
    with _lock:
        if organization_id not in _cache:
            row = repo.get(organization_id)
            _cache[organization_id] = {
                "name": row["name"] or "",
                "description": row["description"] or "",
                "rules": row["rules"] or "",
                "skills": row["skills"],  # None = every skill is allowed
                "tool_policies": row["tool_policies"] or {},  # {tool name: allow | ask | deny}
                "record_templates": row["record_templates"] or {},
            }
        return _cache[organization_id]


def invalidate(organization_id: str | None = None) -> None:
    """Call after a profile is saved so the next request sees the change. No id = forget every organization."""
    with _lock:
        if organization_id is None:
            _cache.clear()
        else:
            _cache.pop(organization_id, None)


def record_columns(organization_id: str, record_type: str) -> str:
    """The saved column list for a record type (e.g. 'invoice'), or '' to let the model choose."""
    templates = get_organization(organization_id)["record_templates"]
    key = (record_type or "").strip().lower()
    for name, columns in templates.items():
        if name.strip().lower() == key:
            return columns or ""
    return ""