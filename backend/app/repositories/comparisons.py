import logging

from psycopg.types.json import Jsonb

from app.core.db import get_conn

logger = logging.getLogger(__name__)


def save_comparison(user, doc_a, doc_b, result):
    try:
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO comparisons (organization_id, workspace_id, department_id, document_a, document_b,
                                           summary, differences, created_by)
                   SELECT d.organization_id, d.workspace_id, %s, d.id, %s, %s, %s, %s
                     FROM documents d WHERE d.id = %s""",
                [
                    doc_a["department_id"],
                    doc_b["id"],
                    result.get("summary", ""),
                    Jsonb(result.get("differences", [])),
                    user.id,
                    doc_a["id"],
                ],
            )
    except Exception:
        logger.exception("Could not save comparison")