"""Author profiles (portrait, bio, dates) from lubimyczytac.pl, cached in the database."""
import logging
import threading
import time
from pathlib import Path

from . import db, ebookmeta, http
from .config import config

log = logging.getLogger("bookhoard.authors")
_job = {"running": False, "done": 0, "total": 0}
_job_lock = threading.Lock()


def photo_dir() -> Path:
    d = config.DATA_DIR / "authors"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get(name: str) -> dict | None:
    rows = db.query("SELECT * FROM authors WHERE name = ?", (name,))
    return dict(rows[0]) if rows else None


def ensure(name: str) -> dict:
    db.execute("INSERT OR IGNORE INTO authors (name) VALUES (?)", (name,))
    return get(name)


def remember_url(name: str, url: str) -> None:
    """Called when a book is matched – its author links are the most reliable source."""
    a = ensure(name)
    if not a.get("lc_url"):
        db.execute("UPDATE authors SET lc_url = ? WHERE id = ?", (url, a["id"]))


def _save_photo(a: dict, data: bytes) -> str | None:
    fname = f"{a['id']}.jpg"
    return fname if ebookmeta.save_cover(data, photo_dir() / fname, max_height=600) else None


def refresh(name: str, lc: bool = True) -> dict:
    """Profile from lubimyczytac; when it has no photo (or no profile), the open sources fill in.

    lc=False skips lubimyczytac (used to give authors already looked up a second chance at a photo)."""
    from . import lubimyczytac, portraits
    a = ensure(name)
    photo, src, page = a.get("photo"), a.get("photo_source"), a.get("photo_page")
    bio, bio_src = a.get("bio"), a.get("bio_source")
    url, status, born, died = a.get("lc_url"), a.get("status") or "none", a.get("born"), a.get("died")
    if lc:
        try:
            if not url:
                best = lubimyczytac.find_author(name)
                url = best["url"] if best and best["score"] >= 0.8 else None
            if url:
                info = lubimyczytac.fetch_author(url)
                status = "ok"
                bio = info.get("bio") or bio
                born, died = info.get("born") or born, info.get("died") or died
                purl = info.get("photo_url") or ""
                if purl and "default-author" not in purl:  # lubimyczytac's grey silhouette isn't a photo
                    try:
                        saved = _save_photo(a, http.get(purl, timeout=20).content)
                        if saved:
                            photo, src, page = saved, "lubimyczytac", url
                    except Exception as e:
                        log.info("author photo download failed for %s: %s", name, e)
            else:
                status = "nomatch"
        except Exception as e:
            log.warning("lubimyczytac lookup failed for %s: %s", name, e)
            status = "error"
    if not photo or not bio:
        try:
            found = portraits.find(name, want_bio=not bio)
        except Exception as e:
            log.info("open-source portrait lookup failed for %s: %s", name, e)
            found = {}
        if not photo and found.get("data"):
            saved = _save_photo(a, found["data"])
            if saved:
                photo, src, page = saved, found["source"], found.get("page")
        if not bio and found.get("bio"):
            bio, bio_src = found["bio"], found.get("bio_source")
        if status in ("nomatch", "error", "none") and (photo or bio):
            status = "ok"
    db.execute("UPDATE authors SET lc_url = ?, photo = ?, photo_source = ?, photo_page = ?, bio = ?, bio_source = ?, "
               "born = ?, died = ?, status = ?, fetched_at = ?, photo_checked = ? WHERE id = ?",
               (url, photo, src, page, bio or None, bio_src, born, died, status, time.time(), time.time(), a["id"]))
    from . import pseudonyms
    try:
        pseudonyms.lookup(name, force=True)  # the bio may have changed; a hand-made list is kept
    except Exception as e:
        log.info("pseudonym lookup failed for %s: %s", name, e)
    return get(name)


def set_photo(name: str, data: bytes) -> dict | None:
    a = ensure(name)
    saved = _save_photo(a, data)
    if not saved:
        return None
    db.execute("UPDATE authors SET photo = ?, photo_source = 'manual', photo_page = NULL, photo_checked = ? "
               "WHERE id = ?", (saved, time.time(), a["id"]))
    return get(name)


def listing() -> list[dict]:
    """Every author in the library with book count, photo and a few cover ids."""
    rows = db.query("SELECT value AS name, COUNT(*) AS count FROM books, json_each(books.authors) "
                    "GROUP BY value")
    info = {r["name"]: dict(r) for r in db.query("SELECT * FROM authors")}
    out = []
    for r in rows:
        a = info.get(r["name"], {})
        covers = [x[0] for x in db.query(
            "SELECT id FROM books WHERE cover IS NOT NULL AND EXISTS "
            "(SELECT 1 FROM json_each(books.authors) WHERE value = ?) ORDER BY added_at DESC LIMIT 3",
            (r["name"],))]
        out.append({"name": r["name"], "count": r["count"], "sort": db.author_sort_name(r["name"]),
                    "id": a.get("id"), "photo": bool(a.get("photo")), "status": a.get("status", "none"),
                    "v": int(a.get("fetched_at") or 0), "covers": covers})
    return sorted(out, key=lambda x: db.pl_key(x["sort"]))


def _todo() -> list[tuple[str, str]]:
    """Authors to look up: never looked up ("lc": lubimyczytac + open sources), looked up before the
    open sources existed and still without a photo ("open"), or without a pen-name check ("pseud")."""
    out = []
    for a in listing():
        row = get(a["name"]) or {}
        if a["status"] == "none":
            out.append((a["name"], "lc"))
        elif not a["photo"] and not row.get("photo_checked"):
            out.append((a["name"], "open"))
        elif not row.get("pseudonyms_checked") and not row.get("pseudonyms_manual"):
            out.append((a["name"], "pseud"))
    return out


def fetch_all_missing() -> dict:
    """Background job: profiles and portraits for every author that still needs one."""
    with _job_lock:
        if _job["running"]:
            return dict(_job)
        todo = _todo()
        _job.update(running=True, done=0, total=len(todo))

    def run():
        try:
            for n, mode in todo:
                if mode == "pseud":
                    from . import pseudonyms
                    pseudonyms.lookup(n)
                else:
                    refresh(n, lc=mode == "lc")
                with _job_lock:
                    _job["done"] += 1
                time.sleep(config.LC_REQUEST_DELAY)
        finally:
            with _job_lock:
                _job["running"] = False

    threading.Thread(target=run, name="author-profiles", daemon=True).start()
    return dict(_job)


def start_auto(interval: int = 600) -> None:
    """AUTO_AUTHOR_PHOTOS: keep author portraits filled in without anyone pressing a button."""
    def loop():
        time.sleep(30)  # let the first library scan finish
        while True:
            try:
                if config.AUTO_AUTHOR_PHOTOS and _todo():
                    fetch_all_missing()
            except Exception:
                log.exception("automatic author lookup failed")
            time.sleep(interval)
    threading.Thread(target=loop, name="author-auto", daemon=True).start()


def job_status() -> dict:
    with _job_lock:
        return dict(_job)
