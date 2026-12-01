"""KEPUB copies of EPUBs with kepubify (Kobo's own EPUB flavour: page/time stats in Nickel, faster).

New EPUBs are queued on import when AUTO_KEPUB is on; existing books can be queued from the
bulk bar. The background loop converts a few at a time and attaches the .kepub.epub to the same
book, next to the EPUB.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import db
from .config import config

log = logging.getLogger("bookhoard.kepub")
PER_RUN = 10


def init() -> None:
    db.execute("CREATE TABLE IF NOT EXISTS kepub_queue (book_id INTEGER PRIMARY KEY, queued_at REAL NOT NULL, "
               "error TEXT)")


def binary() -> str | None:
    return shutil.which(config.KEPUBIFY)


def _epub_without_kepub(book_id: int) -> dict | None:
    files = db.list_files(book_id)
    if any(f["format"] == "kepub" for f in files):
        return None
    return next((f for f in files if f["format"] == "epub"), None)


def enqueue(book_ids: list[int]) -> int:
    n = 0
    for bid in book_ids:
        if _epub_without_kepub(bid):
            db.execute("INSERT OR REPLACE INTO kepub_queue (book_id, queued_at, error) VALUES (?, ?, NULL)", (bid, time.time()))
            n += 1
    return n


def status() -> dict:
    return {"available": bool(binary()),
            "queued": db.query("SELECT COUNT(*) FROM kepub_queue WHERE error IS NULL")[0][0],
            "failed": [dict(r) for r in db.query("SELECT q.book_id, q.error, b.title FROM kepub_queue q "
                                                  "LEFT JOIN books b ON b.id = q.book_id WHERE q.error IS NOT NULL")]}


def convert(book_id: int) -> int | None:
    """Make the KEPUB for one book; returns the new file's id."""
    from . import library
    f = _epub_without_kepub(book_id)
    if not f:
        return None
    exe = binary()
    if not exe:
        raise RuntimeError("kepubify isn't installed")
    src = config.LIBRARY_DIR / f["file_path"]
    name = src.name[:-5] if src.name.lower().endswith(".epub") else src.stem
    target = src.with_name(name + ".kepub.epub")
    with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as tmp:
        out = Path(tmp) / target.name
        r = subprocess.run([exe, "-o", str(out), str(src)], capture_output=True, text=True, timeout=300)
        if r.returncode != 0 or not out.exists():
            raise RuntimeError((r.stderr or r.stdout or "kepubify failed").strip().splitlines()[-1][:300])
        shutil.move(str(out), str(target))
    rel = str(target.relative_to(config.LIBRARY_DIR))
    fid = db.add_file(book_id, rel, "kepub", target.stat().st_size, library.md5sum(target))
    log.info("made %s", target.name)
    return fid


def convert_pending() -> int:
    if not binary():
        return 0
    done = 0
    # a minute's grace: a fresh import is usually being matched with lubimyczytac right then
    for r in db.query("SELECT book_id FROM kepub_queue WHERE error IS NULL AND queued_at < ? ORDER BY queued_at LIMIT ?",
                      (time.time() - 60, PER_RUN)):
        bid = r["book_id"]
        try:
            convert(bid)
            db.execute("DELETE FROM kepub_queue WHERE book_id = ?", (bid,))
            done += 1
        except Exception as e:
            log.warning("KEPUB for book %s failed: %s", bid, e)
            db.execute("UPDATE kepub_queue SET error = ? WHERE book_id = ?", (str(e)[:300] or "failed", bid))
    return done
