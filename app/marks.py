"""Each user's own marks on a book: reading status, star rating and a private note.

status:  "want" (want to read) · "reading" · "read" · "" (explicitly none) · NULL (not set)
         When not set, the status follows reading progress: finished → read, started → reading.
         Progress also moves an explicit status on: starting a "want" book makes it "reading",
         finishing any book makes it "read".
rating:  1…10 = half stars (7 = ★★★½)
"""
from __future__ import annotations

import time

from . import db

STATUSES = ("want", "reading", "read")
MAX_NOTE = 20000


def init() -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS user_books (
        user_id INTEGER NOT NULL, book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
        status TEXT, rating INTEGER, note TEXT, updated_at REAL NOT NULL, PRIMARY KEY (user_id, book_id))""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_user_books_book ON user_books(book_id)")


def status_sql(uid_param: str = "?") -> str:
    """SQL for the effective status of `books.id` (two user-id parameters)."""
    return (f"COALESCE((SELECT ub.status FROM user_books ub WHERE ub.user_id = {uid_param} AND ub.book_id = books.id), "
            f"(SELECT CASE WHEN r.finished_at IS NOT NULL THEN 'read' WHEN r.percentage > 0 THEN 'reading' END "
            f"FROM reading r WHERE r.user_id = {uid_param} AND r.book_id = books.id))")


def _row(user_id: int, book_id: int) -> dict | None:
    rows = db.query("SELECT status, rating, note, updated_at FROM user_books WHERE user_id = ? AND book_id = ?",
                    (user_id, book_id))
    return dict(rows[0]) if rows else None


def _derived(user_id: int, book_id: int) -> str | None:
    rows = db.query("SELECT percentage, finished_at FROM reading WHERE user_id = ? AND book_id = ?", (user_id, book_id))
    if not rows:
        return None
    return "read" if rows[0]["finished_at"] else ("reading" if (rows[0]["percentage"] or 0) > 0 else None)


def get(user_id: int, book_id: int) -> dict:
    r = _row(user_id, book_id) or {}
    st = r.get("status")
    eff = st if st is not None else _derived(user_id, book_id)
    return {"status": eff or None, "status_set": st is not None, "rating": r.get("rating"), "note": r.get("note") or ""}


def for_books(user_id: int, book_ids: list[int]) -> dict[int, dict]:
    """{book_id: {status, rating, note: bool}} for list views (one query each)."""
    if not book_ids:
        return {}
    marks = {bid: {"status": None, "rating": None, "note": False} for bid in book_ids}
    qs = ",".join("?" * len(book_ids))
    for r in db.query(f"SELECT book_id, percentage, finished_at FROM reading WHERE user_id = ? AND book_id IN ({qs})",
                      [user_id, *book_ids]):
        marks[r["book_id"]]["status"] = "read" if r["finished_at"] else ("reading" if (r["percentage"] or 0) > 0 else None)
    for r in db.query(f"SELECT book_id, status, rating, note FROM user_books WHERE user_id = ? AND book_id IN ({qs})",
                      [user_id, *book_ids]):
        m = marks[r["book_id"]]
        if r["status"] is not None:
            m["status"] = r["status"] or None
        m["rating"] = r["rating"]
        m["note"] = bool((r["note"] or "").strip())
    return marks


_UNSET = object()


def update(user_id: int, book_id: int, status=_UNSET, rating=_UNSET, note=_UNSET) -> dict | None:
    """Change any of the three; others stay. status None = back to automatic, "" / "none" = no status."""
    if not db.get_book(book_id):
        return None
    cur = _row(user_id, book_id) or {"status": None, "rating": None, "note": None}
    if status is not _UNSET:
        if status in ("none",):
            status = ""
        if status not in (None, "", *STATUSES):
            raise ValueError("status must be want, reading, read or none")
        cur["status"] = status
    if rating is not _UNSET:
        if rating in (None, "", 0, "0"):
            rating = None
        else:
            rating = int(round(float(rating)))
            if not 1 <= rating <= 10:
                raise ValueError("rating must be 1–10 (half stars)")
        cur["rating"] = rating
    if note is not _UNSET:
        note = (note or "").strip()
        if len(note) > MAX_NOTE:
            raise ValueError("note is too long")
        cur["note"] = note or None
    if cur["status"] is None and cur["rating"] is None and not cur["note"]:
        db.execute("DELETE FROM user_books WHERE user_id = ? AND book_id = ?", (user_id, book_id))
    else:
        db.execute("INSERT INTO user_books (user_id, book_id, status, rating, note, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
                   "ON CONFLICT(user_id, book_id) DO UPDATE SET status = excluded.status, rating = excluded.rating, "
                   "note = excluded.note, updated_at = excluded.updated_at",
                   (user_id, book_id, cur["status"], cur["rating"], cur["note"], time.time()))
    return get(user_id, book_id)


def set_status_many(user_id: int, book_ids: list[int], status) -> int:
    n = 0
    for bid in book_ids:
        if update(user_id, bid, status=status) is not None:
            n += 1
    return n


def on_progress(user_id: int, book_id: int, started: bool, finished: bool) -> None:
    """Called by reading.update: progress moves a set status along (want → reading, anything → read)."""
    r = _row(user_id, book_id)
    if not r or r["status"] is None:
        return  # automatic status already follows the progress
    if finished and r["status"] != "read":
        update(user_id, book_id, status="read")
    elif started and r["status"] in ("want", ""):
        update(user_id, book_id, status="reading")


def counts(user_id: int) -> dict:
    sql = f"SELECT {status_sql()} AS s, COUNT(*) FROM books GROUP BY s"
    out = {s: 0 for s in STATUSES}
    for s, n in db.query(sql, (user_id, user_id)):
        if s in out:
            out[s] = n
    return out
