"""Books by an author that aren't in the library yet (from lubimyczytac's search), cached for a week."""
from __future__ import annotations

import json
import re
import time
import unicodedata

from . import db, lubimyczytac
from .config import config

CACHE_DAYS = 7
FORMAT = 1
TOM = re.compile(r"^(.*?)\s*\(tom\s*([\d.,]+)(?:\s*-\s*([\d.,]+))?\)\s*$", re.I)


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").casefold().replace("ł", "l")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _table() -> None:
    db.execute("CREATE TABLE IF NOT EXISTS author_books (name TEXT PRIMARY KEY, books TEXT, fetched_at REAL)")


def _load(raw):
    try:
        d = json.loads(raw or "")
    except ValueError:
        return None
    return d.get("books") if isinstance(d, dict) and d.get("v") == FORMAT else None


def books(name: str, refresh: bool = False) -> list[dict] | None:
    _table()
    rows = db.query("SELECT * FROM author_books WHERE name = ?", (name,))
    cached = _load(rows[0]["books"]) if rows else None
    if cached is not None and not refresh and time.time() - (rows[0]["fetched_at"] or 0) < CACHE_DAYS * 86400:
        return cached
    try:
        found = lubimyczytac.search_author_books(name)
    except Exception:
        return cached
    out = []
    for c in found:
        series = idx = None
        m = TOM.match(c.get("series") or "")
        if m:
            series = m.group(1).strip()
            if not m.group(3):
                try:
                    idx = float(m.group(2).replace(",", "."))
                except ValueError:
                    pass
        out.append({"title": c["title"], "authors": c["authors"], "url": c["url"], "cover_url": c["cover_url"],
                    "series": series, "index": idx, "omnibus": bool(m and m.group(3)), "rating": c.get("rating")})
    db.execute("INSERT INTO author_books (name, books, fetched_at) VALUES (?, ?, ?) ON CONFLICT(name) DO UPDATE "
               "SET books = excluded.books, fetched_at = excluded.fetched_at",
               (name, json.dumps({"v": FORMAT, "books": out}, ensure_ascii=False), time.time()))
    return out


def missing(name: str, refresh: bool = False) -> dict:
    if not config.SHOW_MISSING_AUTHOR_BOOKS:
        return {"enabled": False}
    found = books(name, refresh)
    if not found:
        return {"enabled": True, "available": False,
                "reason": "lubimyczytac didn't answer – try again later." if found is None
                else "lubimyczytac lists no books by this author."}
    mine = db.search_books(author=name, limit=2000)[0]
    titles = {_fold(b["title"]) for b in mine}
    in_series = {(_fold(b["series"]), float(b["series_index"])) for b in mine if b.get("series") and b.get("series_index") is not None}
    seen, out = set(), []
    for b in found:
        if b.get("omnibus"):
            continue  # "tom 1-3" collections
        ft = _fold(b["title"])
        if not ft or ft in seen:
            continue  # another edition of the same book
        seen.add(ft)
        owned = ft in titles or any(min(len(ft), len(t)) >= 8 and (ft in t or t in ft) for t in titles) or \
            (b.get("series") and b.get("index") is not None and (_fold(b["series"]), b["index"]) in in_series)
        if not owned:
            out.append(b)
    return {"enabled": True, "available": True, "missing": out, "total": len(seen), "owned": len(seen) - len(out)}
