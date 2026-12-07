"""The activity log: every probe that changes a status, every change made to a service, and who made it."""

from backend import db, security

KEEP = 5000


def record(kind: str, summary: str, target: str = "", ok: bool = True, detail: dict | None = None) -> None:
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO events (id, at, actor, kind, target, summary, ok, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (db.new_id("evt"), db.now_ms(), security.current_user() or "system", kind, target, summary[:1000], int(ok), db.dumps(detail or {})),
        )
        conn.execute("DELETE FROM events WHERE id IN (SELECT id FROM events ORDER BY at DESC LIMIT -1 OFFSET ?)", (KEEP,))


def recent(limit: int = 100, target: str = "", offset: int = 0) -> list[dict]:
    limit = max(1, min(int(limit), 500))
    where, params = ("WHERE target = ?", (target,)) if target else ("", ())
    with db.connection() as conn:
        rows = conn.execute(f"SELECT * FROM events {where} ORDER BY at DESC LIMIT ? OFFSET ?", (*params, limit, max(0, int(offset)))).fetchall()
    return [{**dict(row), "ok": bool(row["ok"]), "detail": db.loads(row["detail"], {})} for row in rows]
