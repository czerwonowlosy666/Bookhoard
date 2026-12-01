"""Which volumes of a series are missing from the library, using the cycle page on lubimyczytac."""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata

from . import db, lubimyczytac
from .config import config

log = logging.getLogger("bookhoard.series")
CACHE_DAYS = 7
FORMAT = 2  # bump to throw away cached lists parsed by an older, less strict parser


def _ensure_table() -> None:
    db.execute("CREATE TABLE IF NOT EXISTS series_info (name TEXT PRIMARY KEY, lc_url TEXT, "
               "volumes TEXT, fetched_at REAL)")


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").casefold().replace("ł", "l")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _cycle_url(name: str) -> str | None:
    """The /cykl/ page, from any matched book of this series."""
    for r in db.query("SELECT lc_url FROM books WHERE series = ? AND lc_url LIKE '%lubimyczytac.pl/ksiazka/%' "
                      "ORDER BY COALESCE(series_index, 999) LIMIT 3", (name,)):
        try:
            u = lubimyczytac.fetch_book(r[0]).get("series_url")
        except Exception as e:
            log.info("couldn't read %s: %s", r[0], e)
            continue
        if u:
            return u
    return None


def _cached(name: str) -> dict | None:
    _ensure_table()
    rows = db.query("SELECT * FROM series_info WHERE name = ?", (name,))
    return dict(rows[0]) if rows else None


def volumes(name: str, refresh: bool = False) -> tuple[list[dict] | None, str | None]:
    """All volumes known on lubimyczytac (cached for a week). (None, reason) when unavailable."""
    row = _cached(name)
    cached = _load(row["volumes"]) if row else None
    if cached is not None and not refresh and time.time() - (row["fetched_at"] or 0) < CACHE_DAYS * 86400:
        return cached, row["lc_url"]
    url = (row or {}).get("lc_url") or _cycle_url(name)
    if not url:
        db.execute("INSERT INTO series_info (name, lc_url, volumes, fetched_at) VALUES (?, NULL, NULL, ?) "
                   "ON CONFLICT(name) DO UPDATE SET fetched_at = excluded.fetched_at", (name, time.time()))
        return None, None
    try:
        data = lubimyczytac.fetch_series(url)
    except Exception as e:
        log.info("couldn't read series page %s: %s", url, e)
        if cached is not None:
            return cached, row["lc_url"]
        return None, url
    vols = data["volumes"]
    db.execute("INSERT INTO series_info (name, lc_url, volumes, fetched_at) VALUES (?, ?, ?, ?) "
               "ON CONFLICT(name) DO UPDATE SET lc_url = excluded.lc_url, volumes = excluded.volumes, "
               "fetched_at = excluded.fetched_at",
               (name, url, json.dumps({"v": FORMAT, "volumes": vols}, ensure_ascii=False), time.time()))
    return vols, url


def _load(raw: str | None) -> list[dict] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if isinstance(data, dict) and data.get("v") == FORMAT:
        return data.get("volumes") or []
    return None  # old format: fetch again


def missing(name: str, refresh: bool = False) -> dict:
    """{"volumes": [...with "owned"], "missing": [...], "total", "owned", "url"} for a series in the library."""
    if not config.SHOW_MISSING_VOLUMES:
        return {"enabled": False}
    vols, url = volumes(name, refresh)
    if not vols:  # None: no cycle page; []: the page couldn't be read as a list of volumes
        return {"enabled": True, "available": False, "url": url,
                "reason": "No book of this series is matched with lubimyczytac yet." if not url
                else "lubimyczytac didn't answer – try again later." if vols is None
                else "Couldn't read the list of volumes from lubimyczytac."}
    books = db.query("SELECT title, series_index FROM books WHERE series = ?", (name,))
    have_idx = {float(b["series_index"]) for b in books if b["series_index"] is not None}
    have_titles = {_fold(b["title"]) for b in books}
    seen_idx: set[float] = set()
    out = []
    for v in vols:
        if v.get("index_to") is not None:  # an omnibus ("tom 1-2") isn't a volume of its own
            continue
        idx = v.get("index")
        if idx is not None and idx in seen_idx:
            continue  # another edition of a volume already listed
        if idx is not None:
            seen_idx.add(idx)
        ft = _fold(v["title"])
        owned = (idx is not None and idx in have_idx) or ft in have_titles or \
            any(ft and (ft in t or t in ft) and min(len(ft), len(t)) >= 6 for t in have_titles)
        out.append({**v, "owned": owned})
    out.sort(key=lambda v: (v["index"] is None, v["index"] or 0))
    miss = [v for v in out if not v["owned"]]
    return {"enabled": True, "available": True, "url": url, "volumes": out, "missing": miss,
            "total": len(out), "owned": len(out) - len(miss)}


def known_totals() -> dict[str, int]:
    """Series sizes already fetched (for 'owned / total' on series cards)."""
    _ensure_table()
    out = {}
    for r in db.query("SELECT name, volumes FROM series_info WHERE volumes IS NOT NULL"):
        vols = _load(r["volumes"])
        if vols is None:
            continue
        idx = {v.get("index") for v in vols if v.get("index_to") is None and v.get("index") is not None}
        out[r["name"]] = len(idx) or len(vols)
    return out
