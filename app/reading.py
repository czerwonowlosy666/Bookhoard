"""Reading progress per user (from KOReader's sync and the web reader) and reading statistics.

KOReader names a book by a "partial MD5" of the file (11 samples of 1 KB, see `partial_md5`), so
every library file gets that digest. Files change when Bookhoard writes metadata or a cover into
them, so old digests are kept – a copy downloaded to the Kobo earlier still finds its book.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import threading
import time
from pathlib import Path

from . import db
from .config import config

log = logging.getLogger("bookhoard.reading")
FINISHED = 0.985          # KOReader rarely reports exactly 100 %
DEFAULT_PAGES = 320       # page estimate for books without a page count
MIN_PER_PAGE = 1.2        # reading-time estimate


def init() -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS reading (
        user_id INTEGER NOT NULL, book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
        percentage REAL NOT NULL DEFAULT 0, device TEXT, source TEXT, updated_at REAL NOT NULL,
        started_at REAL, finished_at REAL, PRIMARY KEY (user_id, book_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS reading_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, book_id INTEGER NOT NULL,
        percentage REAL NOT NULL, delta REAL NOT NULL, at REAL NOT NULL, device TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_revents_user ON reading_events(user_id, at)")
    db.execute("""CREATE TABLE IF NOT EXISTS kosync_progress (
        user_id INTEGER NOT NULL, document TEXT NOT NULL, progress TEXT, percentage REAL, device TEXT,
        device_id TEXT, timestamp INTEGER NOT NULL, PRIMARY KEY (user_id, document))""")
    db.execute("""CREATE TABLE IF NOT EXISTS file_digests (
        digest TEXT PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
        created_at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS reading_goals (
        user_id INTEGER NOT NULL, year INTEGER NOT NULL, books INTEGER NOT NULL, PRIMARY KEY (user_id, year))""")


# ------------------------------------------------------------------ KOReader document ids

def partial_md5(path: Path) -> str | None:
    """KOReader's util.partialMD5: 1 KB samples at offsets 0 and 1024·4^i (i = 0…10)."""
    h = hashlib.md5()
    try:
        with open(path, "rb") as f:
            for i in range(-1, 11):
                f.seek(0 if i == -1 else 1024 << (2 * i))
                chunk = f.read(1024)
                if not chunk:
                    break
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def remember_digest(book_id: int, path: Path) -> None:
    d = partial_md5(path)
    if d:
        db.execute("INSERT OR REPLACE INTO file_digests (digest, book_id, created_at) VALUES (?, ?, ?)",
                   (d, book_id, time.time()))


def remember_book(book_id: int) -> None:
    for f in db.list_files(book_id):
        remember_digest(book_id, config.LIBRARY_DIR / f["file_path"])


_seen_mtime: dict[int, float] = {}


def backfill_digests() -> int:
    """Digest every library file that is new or changed since it was last looked at (the file's
    modification time is checked; only changed files are read)."""
    n = 0
    for r in db.query("SELECT id, book_id, file_path FROM book_files"):
        p = config.LIBRARY_DIR / r["file_path"]
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if _seen_mtime.get(r["id"]) == m:
            continue
        _seen_mtime[r["id"]] = m
        d = partial_md5(p)
        if d and not db.query("SELECT 1 FROM file_digests WHERE digest = ?", (d,)):
            db.execute("INSERT OR IGNORE INTO file_digests (digest, book_id, created_at) VALUES (?, ?, ?)",
                       (d, r["book_id"], time.time()))
            n += 1
    return n


def start_backfill() -> None:
    def run():
        try:
            n = backfill_digests()
            if n:
                log.info("KOReader sync: indexed %d book files", n)
        except Exception:
            log.exception("indexing book files for KOReader sync failed")
    threading.Thread(target=run, name="kosync-index", daemon=True).start()


def book_for_document(document: str) -> int | None:
    rows = db.query("SELECT book_id FROM file_digests WHERE digest = ?", ((document or "").lower(),))
    return rows[0][0] if rows else None


# ------------------------------------------------------------------ progress

def get(user_id: int, book_id: int) -> dict | None:
    rows = db.query("SELECT percentage, device, source, updated_at, started_at, finished_at FROM reading "
                    "WHERE user_id = ? AND book_id = ?", (user_id, book_id))
    if not rows:
        return None
    r = dict(rows[0])
    r["finished"] = bool(r["finished_at"])
    return r


def update(user_id: int, book_id: int, percentage: float, source: str = "web", device: str | None = None,
           at: float | None = None) -> dict | None:
    """Record a new position (0…1). Moving forward is counted for the statistics."""
    if not db.get_book(book_id):
        return None
    at = at or time.time()
    pct = max(0.0, min(1.0, float(percentage)))
    old = get(user_id, book_id)
    prev = old["percentage"] if old else 0.0
    finished_at = (old or {}).get("finished_at")
    if pct >= FINISHED and not finished_at:
        finished_at = at
    started = (old or {}).get("started_at") or at
    db.execute("INSERT INTO reading (user_id, book_id, percentage, device, source, updated_at, started_at, finished_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id, book_id) DO UPDATE SET percentage = excluded.percentage, "
               "device = excluded.device, source = excluded.source, updated_at = excluded.updated_at, "
               "started_at = COALESCE(reading.started_at, excluded.started_at), finished_at = excluded.finished_at",
               (user_id, book_id, pct, device, source, at, started, finished_at))
    delta = pct - prev
    if abs(delta) > 0.0005:
        db.execute("INSERT INTO reading_events (user_id, book_id, percentage, delta, at, device) VALUES (?, ?, ?, ?, ?, ?)",
                   (user_id, book_id, pct, delta, at, device))
    from . import marks
    marks.on_progress(user_id, book_id, started=delta > 0.0005,
                      finished=bool(finished_at) and not (old or {}).get("finished_at"))
    return get(user_id, book_id)


def set_finished(user_id: int, book_id: int, finished: bool) -> dict | None:
    if finished:
        r = update(user_id, book_id, 1.0, source="manual")
        return r
    db.execute("UPDATE reading SET finished_at = NULL WHERE user_id = ? AND book_id = ?", (user_id, book_id))
    from . import marks
    if marks.get(user_id, book_id)["status"] == "read":
        marks.update(user_id, book_id, status=None)  # back to following the progress
    return get(user_id, book_id)


def clear(user_id: int, book_ids: list[int] | None = None, keep_finished: bool = True) -> None:
    """Take books off "Continue reading" (finished ones keep their status unless keep_finished=False)."""
    cond = "" if keep_finished is False else " AND finished_at IS NULL"
    if book_ids is None:
        db.execute(f"DELETE FROM reading WHERE user_id = ?{cond}", (user_id,))
    else:
        for b in book_ids:
            db.execute(f"DELETE FROM reading WHERE user_id = ? AND book_id = ?{cond}", (user_id, b))


def in_progress(user_id: int, limit: int = 30) -> list[dict]:
    rows = db.query("SELECT book_id, percentage, updated_at, device FROM reading WHERE user_id = ? "
                    "AND finished_at IS NULL AND percentage > 0 ORDER BY updated_at DESC LIMIT ?", (user_id, limit))
    return [dict(r) for r in rows]


def finished_ids(user_id: int) -> set[int]:
    return {r[0] for r in db.query("SELECT book_id FROM reading WHERE user_id = ? AND finished_at IS NOT NULL", (user_id,))}


# ------------------------------------------------------------------ statistics

def _pages(book: dict | None) -> int:
    try:
        p = int((book or {}).get("pages") or 0)
    except (TypeError, ValueError):
        p = 0
    return p if p > 10 else DEFAULT_PAGES


def set_goal(user_id: int, year: int, books: int) -> None:
    if books <= 0:
        db.execute("DELETE FROM reading_goals WHERE user_id = ? AND year = ?", (user_id, year))
    else:
        db.execute("INSERT OR REPLACE INTO reading_goals (user_id, year, books) VALUES (?, ?, ?)", (user_id, year, books))


def stats(user_id: int, year: int | None = None) -> dict:
    year = year or dt.date.today().year
    start = dt.datetime(year, 1, 1).timestamp()
    end = dt.datetime(year + 1, 1, 1).timestamp()
    pages_cache: dict[int, int] = {}

    def pages_of(bid: int) -> int:
        if bid not in pages_cache:
            pages_cache[bid] = _pages(db.get_book(bid))
        return pages_cache[bid]

    months = [{"month": m, "pages": 0, "finished": 0} for m in range(1, 13)]
    days: dict[str, int] = {}
    # a book's first sync landing far in (> 30 %) was read before Bookhoard knew about it: not counted
    for e in db.query("SELECT book_id, delta, at FROM reading_events WHERE user_id = ? AND at >= ? AND at < ? AND delta > 0 "
                      "AND NOT (percentage - delta < 0.001 AND delta > 0.3)", (user_id, start, end)):
        pages = e["delta"] * pages_of(e["book_id"])
        d = dt.datetime.fromtimestamp(e["at"])
        months[d.month - 1]["pages"] += pages
        key = d.date().isoformat()
        days[key] = days.get(key, 0) + pages
    finished = []
    for r in db.query("SELECT book_id, finished_at FROM reading WHERE user_id = ? AND finished_at >= ? AND finished_at < ? "
                      "ORDER BY finished_at DESC", (user_id, start, end)):
        b = db.get_book(r["book_id"])
        if not b:
            continue
        months[dt.datetime.fromtimestamp(r["finished_at"]).month - 1]["finished"] += 1
        finished.append({"id": b["id"], "title": b["title"], "authors": b["authors"], "cover": b.get("cover"),
                         "cover_color": b.get("cover_color"), "finished_at": r["finished_at"]})
    # streak: consecutive days with reading, ending today or yesterday
    all_days = {dt.datetime.fromtimestamp(r[0]).date() for r in
                db.query("SELECT at FROM reading_events WHERE user_id = ? AND delta > 0", (user_id,))}
    streak, d = 0, dt.date.today()
    if d not in all_days:
        d -= dt.timedelta(days=1)
    while d in all_days:
        streak += 1
        d -= dt.timedelta(days=1)
    total_pages = sum(m["pages"] for m in months)
    goal = db.query("SELECT books FROM reading_goals WHERE user_id = ? AND year = ?", (user_id, year))
    years = sorted({dt.datetime.fromtimestamp(r[0]).year for r in
                    db.query("SELECT at FROM reading_events WHERE user_id = ? UNION SELECT finished_at FROM reading "
                             "WHERE user_id = ? AND finished_at IS NOT NULL", (user_id, user_id))} | {year}, reverse=True)
    for m in months:
        m["pages"] = round(m["pages"])
    return {
        "year": year, "years": years,
        "finished": finished, "finished_count": len(finished),
        "goal": goal[0][0] if goal else None,
        "pages": round(total_pages), "minutes": round(total_pages * MIN_PER_PAGE),
        "days_read": len(days), "streak": streak,
        "months": months,
        "reading_now": len(in_progress(user_id)),
    }


def wrapped(user_id: int, year: int | None = None) -> dict:
    """The year in review: totals plus the highlights (favourite author and genre, longest book,
    fastest read, best month, longest streak)."""
    base = stats(user_id, year)
    year = base["year"]
    books = []
    for f in base["finished"]:
        b = db.get_book(f["id"]) or {}
        r = get(user_id, f["id"]) or {}
        days = None
        if r.get("started_at") and r.get("finished_at"):
            days = max(1, round((r["finished_at"] - r["started_at"]) / 86400))
        books.append({**f, "pages": b.get("pages"), "tags": b.get("tags") or [], "series": b.get("series"), "days": days})
    authors: dict[str, int] = {}
    tags: dict[str, int] = {}
    for b in books:
        for a in b["authors"][:1]:
            authors[a] = authors.get(a, 0) + 1
        for t in b["tags"]:
            tags[t] = tags.get(t, 0) + 1
    top = lambda d, n: [{"name": k, "count": v} for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]
    with_pages = [b for b in books if b.get("pages")]
    timed = [b for b in books if b.get("days")]
    # longest streak inside the year
    start = dt.date(year, 1, 1)
    end = dt.date(year, 12, 31)
    days = sorted({dt.datetime.fromtimestamp(r[0]).date() for r in
                   db.query("SELECT at FROM reading_events WHERE user_id = ? AND delta > 0", (user_id,))
                   if start <= dt.datetime.fromtimestamp(r[0]).date() <= end})
    best_streak, run = 0, 0
    for i, d in enumerate(days):
        run = run + 1 if i and (d - days[i - 1]).days == 1 else 1
        best_streak = max(best_streak, run)
    weekdays = [0] * 7
    for d in days:
        weekdays[d.weekday()] += 1
    best_month = max(base["months"], key=lambda m: m["pages"]) if base["pages"] else None
    return {
        **base,
        "books": books,
        "top_authors": top(authors, 3),
        "top_tags": top(tags, 5),
        "longest_book": max(with_pages, key=lambda b: b["pages"]) if with_pages else None,
        "fastest": min(timed, key=lambda b: b["days"]) if timed else None,
        "best_month": best_month["month"] if best_month and best_month["pages"] else None,
        "best_streak": best_streak,
        "weekday": max(range(7), key=lambda i: weekdays[i]) if days else None,
        "first": books[-1] if books else None,
        "last": books[0] if books else None,
    }
