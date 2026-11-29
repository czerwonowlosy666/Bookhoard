"""Client for a Shelfmark instance (https://github.com/calibrain/shelfmark).

Bookhoard's Discover page searches through Shelfmark's JSON API and asks Shelfmark to
download the chosen release. Shelfmark saves the file into its download folder, which is
mapped to our ingest folder, so the book is imported and matched like any other drop.

API used (see Shelfmark's docs/api-access.md):
  GET  /api/release-sources                         which sources are enabled
  GET  /api/releases?source=…&query=…&lang=…&format=…   direct search of one source
  POST /api/releases/download                       queue one release
  GET  /api/status                                  download queue
  POST /api/download/<id>/retry, DELETE /api/download/<id>/cancel
  GET  /api/covers/<id>?url=…                        cached cover images
Auth, in this order: `Authorization: Bearer <SHELFMARK_API_KEY>`; or a normal login
(POST /api/auth/login with SHELFMARK_USER / SHELFMARK_PASSWORD, session cookie kept and
renewed on 401); or nothing, when Shelfmark runs without authentication.
"""
from __future__ import annotations

import base64
import collections
import re
import hashlib
import json
import threading
from urllib.parse import parse_qs, urlencode, urlsplit

import requests

from . import db
from .config import config

SEARCH_TIMEOUT = 180  # Shelfmark may need a while to get past a mirror's bot check
DEFAULT_SOURCE = "direct_download"
_cache: "collections.OrderedDict[str, dict]" = collections.OrderedDict()
_cache_lock = threading.Lock()


class ShelfmarkError(RuntimeError):
    pass


def enabled() -> bool:
    return bool(config.SHELFMARK_URL)


_session_obj: requests.Session | None = None
_login_lock = threading.Lock()
_logged_in_as: str | None = None


def _session() -> requests.Session:
    global _session_obj
    if _session_obj is None:
        s = requests.Session()
        s.trust_env = False  # a LAN service: never route it through OUTBOUND_PROXY / env proxies
        s.headers.update({"Accept": "application/json", "User-Agent": "Bookhoard"})
        _session_obj = s
    s = _session_obj
    if config.SHELFMARK_API_KEY:
        s.headers["Authorization"] = f"Bearer {config.SHELFMARK_API_KEY}"
    else:
        s.headers.pop("Authorization", None)
    return s


def _uses_login() -> bool:
    return bool(not config.SHELFMARK_API_KEY and config.SHELFMARK_USER and config.SHELFMARK_PASSWORD)


def _login(force: bool = False) -> None:
    """Sign in with SHELFMARK_USER / SHELFMARK_PASSWORD; the cookie stays in the shared session."""
    global _logged_in_as
    with _login_lock:
        if _logged_in_as == config.SHELFMARK_USER and not force:
            return
        s = _session()
        s.cookies.clear()
        try:
            r = s.post(config.SHELFMARK_URL + "/api/auth/login", timeout=20,
                       json={"username": config.SHELFMARK_USER, "password": config.SHELFMARK_PASSWORD,
                             "remember_me": True})
        except requests.exceptions.RequestException:
            raise ShelfmarkError(f"Can't reach Shelfmark at {config.SHELFMARK_URL}. Is the container "
                                 "running and is SHELFMARK_URL the address Bookhoard can see "
                                 "(e.g. http://192.168.1.10:8084, not localhost)?") from None
        if r.status_code != 200:
            _logged_in_as = None
            msg = _message(r)
            if r.status_code in (401, 403) and not msg.endswith(("locked", "disabled")):
                msg = msg or "Shelfmark: wrong user name or password"
            raise ShelfmarkError((msg or f"Shelfmark login failed (HTTP {r.status_code})")
                                 + " – check SHELFMARK_USER and SHELFMARK_PASSWORD.")
        _logged_in_as = config.SHELFMARK_USER


def _call(method: str, path: str, timeout: float = 30, **kw):
    if not enabled():
        raise ShelfmarkError("Shelfmark is not configured (set SHELFMARK_URL).")
    if _uses_login():
        _login()
    url = config.SHELFMARK_URL + path
    try:
        r = _session().request(method, url, timeout=timeout, **kw)
        if r.status_code == 401 and _uses_login():  # session expired or Shelfmark restarted
            _login(force=True)
            r = _session().request(method, url, timeout=timeout, **kw)
    except requests.exceptions.Timeout:
        raise ShelfmarkError("Shelfmark did not answer in time. The source may be slow or blocked – "
                             "try again, or check Shelfmark's own page.") from None
    except requests.exceptions.ConnectionError:
        raise ShelfmarkError(f"Can't reach Shelfmark at {config.SHELFMARK_URL}. Is the container "
                             "running and is SHELFMARK_URL the address Bookhoard can see "
                             "(e.g. http://192.168.1.10:8084, not localhost)?") from None
    if r.status_code == 401:
        if config.SHELFMARK_API_KEY:
            raise ShelfmarkError("Shelfmark refused the API key (401). Use the same SHELFMARK_API_KEY "
                                 "in Shelfmark and in Bookhoard.")
        raise ShelfmarkError("Shelfmark asks for a login (401). Set SHELFMARK_USER and "
                             "SHELFMARK_PASSWORD (or SHELFMARK_API_KEY) in Bookhoard.")
    if r.status_code == 403:
        raise ShelfmarkError(_message(r) or "Shelfmark: forbidden (403). This account may not be "
                             "allowed to download – use an admin account or the API key.")
    if r.status_code >= 400:
        raise ShelfmarkError(_message(r) or f"Shelfmark: HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError:
        raise ShelfmarkError("Shelfmark answered with something that isn't JSON – check SHELFMARK_URL "
                             "(it should be the Shelfmark web address, without /api).") from None


def _message(r: requests.Response) -> str:
    try:
        d = r.json()
    except ValueError:
        return ""
    if isinstance(d, dict):
        for k in ("message", "error"):
            if isinstance(d.get(k), str) and d[k].strip():
                return "Shelfmark: " + d[k].strip()
    return ""


# ------------------------------------------------------------------ sources

def sources() -> list[dict]:
    """Enabled sources whose search results are directly downloadable e-book releases."""
    out = []
    for s in _call("GET", "/api/release-sources") or []:
        if not isinstance(s, dict) or not s.get("enabled") or not s.get("browse_results_are_releases"):
            continue
        if "ebook" not in (s.get("supported_content_types") or ["ebook"]):
            continue
        out.append({"name": s["name"], "label": s.get("display_name") or s["name"]})
    out.sort(key=lambda s: s["name"] != DEFAULT_SOURCE)
    return out


# ------------------------------------------------------------------ search

def _remember(release: dict) -> str:
    token = hashlib.sha1(json.dumps([release.get("source"), release.get("source_id")]).encode()).hexdigest()[:16]
    with _cache_lock:
        _cache[token] = release
        _cache.move_to_end(token)
        while len(_cache) > 2000:
            _cache.popitem(last=False)
    return token


COVER_PATH = re.compile(r"^(/[^?#]*)?/api/covers/[^/?#]+")
_allowed_covers: "collections.OrderedDict[str, None]" = collections.OrderedDict()  # only previews Shelfmark gave us


def _cover(preview) -> str | None:
    """Every thumbnail goes through Bookhoard: Shelfmark's cover cache needs its login, and outside
    images (Anna's Archive's CDN) often refuse requests from another site."""
    if not isinstance(preview, str) or not preview:
        return None
    if COVER_PATH.match(preview) or preview.startswith(("http://", "https://")):
        with _cache_lock:
            _allowed_covers[preview] = None
            _allowed_covers.move_to_end(preview)
            while len(_allowed_covers) > 5000:
                _allowed_covers.popitem(last=False)
        return "/api/shelfmark/cover?" + urlencode({"p": preview})
    return None


def _normalise(rel: dict, owned: set[str]) -> dict:
    extra = rel.get("extra") if isinstance(rel.get("extra"), dict) else {}
    sid = str(rel.get("source_id") or "")
    return {
        "token": _remember(rel),
        "source": rel.get("source") or "",
        "source_label": rel.get("indexer") or rel.get("source") or "",
        "title": rel.get("title") or "",
        "author": extra.get("author") or "",
        "ext": (rel.get("format") or "").lower(),
        "lang": rel.get("language") or extra.get("language") or "",
        "size": rel.get("size") or "",
        "year": str(extra.get("year") or ""),
        "publisher": extra.get("publisher") or "",
        "cover_url": _cover(extra.get("preview")),
        "info_url": rel.get("info_url") or "",
        "in_library": sid.lower() in owned,
    }


SORTS = ["relevance", "downloads", "newest", "oldest", "largest", "smallest", "newest_added", "oldest_added"]
CONTENTS = ["book_fiction", "book_nonfiction", "book_unknown", "book_comic", "magazine", "standards_document"]


def search(q: str, lang: str | None = None, ext: str | None = None, source: str | None = None,
           author: str | None = None, title: str | None = None, sort: str | None = None,
           content: str | None = None) -> dict:
    """Direct search of one Shelfmark source. author/title search those fields only (much narrower than
    the free-text query); sort picks which 50 of the matches Anna's Archive hands back."""
    params: list[tuple[str, str]] = [("source", source or DEFAULT_SOURCE), ("query", q or ""),
                                     ("content_type", "ebook")]
    if lang:
        params.append(("lang", lang))
    if ext:
        params.append(("format", ext))
    if author:
        params.append(("author", author))
    if title:
        params.append(("title", title))
    if sort and sort in SORTS and sort != "relevance":
        params.append(("sort", sort))
    if content and content in CONTENTS:
        params.append(("content", content))
    data = _call("GET", "/api/releases?" + urlencode(params), timeout=SEARCH_TIMEOUT) or {}
    owned = {m.lower() for m in db.library_md5s()}
    releases = [r for r in data.get("releases") or [] if isinstance(r, dict)]
    results = [_normalise(r, owned) for r in releases
               if (r.get("content_type") or "ebook") != "audiobook"]
    info = next(iter((data.get("search_info") or {}).values()), {}) or {}
    return {"results": results, "total": info.get("total_results"),
            "errors": [e for e in data.get("errors") or [] if isinstance(e, str)]}


# ------------------------------------------------------------------ download & queue

def download(token: str) -> dict:
    with _cache_lock:
        rel = _cache.get(token)
    if not rel:
        raise ShelfmarkError("That search result has expired – search again and click Get.")
    extra = rel.get("extra") if isinstance(rel.get("extra"), dict) else {}
    payload = {
        "source": rel.get("source"),
        "source_id": rel.get("source_id"),
        "title": rel.get("title"),
        "author": extra.get("author") or "",
        "year": extra.get("year"),
        "format": rel.get("format"),
        "size": rel.get("size"),
        "size_bytes": rel.get("size_bytes"),
        "download_url": rel.get("download_url"),
        "protocol": rel.get("protocol"),
        "indexer": rel.get("indexer"),
        "seeders": rel.get("seeders"),
        "extra": extra,
        "preview": extra.get("preview"),
        "content_type": rel.get("content_type") or "ebook",
    }
    return _call("POST", "/api/releases/download", json={k: v for k, v in payload.items() if v is not None})


ACTIVE = {"queued", "resolving", "locating", "downloading"}


def status() -> list[dict]:
    data = _call("GET", "/api/status") or {}
    hidden = {r[0] for r in db.query("SELECT task_id FROM shelfmark_hidden")}
    tasks = []
    for group, items in data.items():
        if not isinstance(items, dict):
            continue
        for tid, t in items.items():
            if not isinstance(t, dict):
                continue
            if (t.get("content_type") or "ebook") == "audiobook":
                continue
            if str(t.get("id") or tid) in hidden:
                continue
            st = t.get("status") or group
            tasks.append({
                "id": t.get("id") or tid,
                "title": t.get("title") or "",
                "author": t.get("author") or "",
                "ext": (t.get("format") or "").lower(),
                "size": t.get("size") or "",
                "status": st,
                "active": st in ACTIVE,
                "progress": float(t.get("progress") or 0) / 100.0,
                "message": t.get("status_message") or "",
                "retry": bool(t.get("retry_available")),
                "cover_url": _cover(t.get("preview")),
                "added": t.get("added_time"),
                "finished": t.get("finished_at"),
                "path": t.get("download_path") or "",
            })
    tasks.sort(key=lambda t: (not t["active"], -(t["added"] or 0)))
    return tasks


def hide(task_ids: list[str]) -> int:
    """Remove finished downloads from Bookhoard's list (and, if Shelfmark allows, from its activity)."""
    import time as _time
    n = 0
    for tid in {str(t) for t in task_ids if t}:
        db.execute("INSERT OR REPLACE INTO shelfmark_hidden (task_id, hidden_at) VALUES (?, ?)", (tid, _time.time()))
        n += 1
        try:
            _call("POST", "/api/activity/dismiss", json={"item_type": "download", "item_key": f"download:{tid}"})
        except ShelfmarkError:
            pass  # best effort – hiding in Bookhoard is what counts
    return n


def finished_ids() -> list[str]:
    return [t["id"] for t in status() if not t["active"]]


def retry(task_id: str) -> dict:
    return _call("POST", f"/api/download/{requests.utils.quote(task_id, safe='')}/retry")


def cancel(task_id: str) -> dict:
    return _call("DELETE", f"/api/download/{requests.utils.quote(task_id, safe='')}/cancel")


def _origin() -> str:
    u = urlsplit(config.SHELFMARK_URL)
    return f"{u.scheme}://{u.netloc}"


def _image(r) -> tuple[bytes, str] | None:
    ctype = r.headers.get("Content-Type", "")
    if r.status_code == 200 and (ctype.startswith("image/") or r.content[:3] in (b"\xff\xd8\xff", b"\x89PN", b"RIF", b"GIF")):
        return r.content, ctype if ctype.startswith("image/") else "image/jpeg"
    return None


def cover(path: str) -> tuple[bytes, str]:
    """Thumbnail for a search result or a queued download.

    path is either Shelfmark's cover-cache path (/api/covers/<id>?url=<base64>, possibly under a
    URL_BASE such as /shelfmark/api/covers/...) or an outside image address."""
    if not enabled():
        raise ShelfmarkError("Shelfmark is not configured")
    if path not in _allowed_covers:  # never fetch addresses that didn't come from Shelfmark
        raise ShelfmarkError("unknown cover")
    original = None
    if COVER_PATH.match(path):
        q = parse_qs(urlsplit(path).query).get("url")
        if q:
            try:
                original = base64.urlsafe_b64decode(q[0] + "=" * (-len(q[0]) % 4)).decode()
            except Exception:
                original = None
        if _uses_login():
            _login()
        try:
            got = _image(_session().get(_origin() + path, timeout=20))  # path already carries URL_BASE
            if got:
                return got
        except requests.RequestException:
            pass
    elif path.startswith(("http://", "https://")):
        original = path
    else:
        raise ShelfmarkError("bad cover path")
    # Shelfmark's cover cache is off or failed: fetch the image ourselves
    if original and original.startswith(("http://", "https://")):
        from . import http
        try:
            got = _image(http.session().get(original, timeout=20, headers={"Referer": ""}))
            if got:
                return got
        except Exception:
            pass
    raise ShelfmarkError("no cover")


def check() -> dict:
    """Quick connectivity/auth test for the settings notice."""
    try:
        src = sources()
        return {"ok": True, "sources": src}
    except ShelfmarkError as e:
        return {"ok": False, "error": str(e)}


def _norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").casefold()
    return "".join(ch for ch in s if ch.isalnum())


def annotate_imports(tasks: list[dict]) -> list[dict]:
    """For finished Shelfmark downloads, tell whether Bookhoard has picked the file up.

    import_state: imported | waiting (file sits in our ingest folder) | failed | missing | importing
    """
    import time as _time
    from pathlib import PurePosixPath
    from . import library
    pending = {p.name: p for p in library._ingest_candidates()}
    recent = list(library.recent_ingest)
    grace = 2 * config.SCAN_INTERVAL + 20
    for t in tasks:
        if t["status"] != "complete":
            continue
        book_id = None
        tid = str(t["id"]).lower()
        if len(tid) == 32 and all(c in "0123456789abcdef" for c in tid):
            row = db.query("SELECT book_id FROM book_files WHERE lower(md5) = ?", (tid,))
            book_id = row[0][0] if row else None
        name = PurePosixPath(t.get("path") or "").name
        if not book_id:
            for r in recent:
                if r.get("book_id") and ((name and r["file"] == name) or _norm(r["title"]) == _norm(t["title"])):
                    book_id = r["book_id"]
                    break
        if not book_id and t["title"]:
            row = db.query("SELECT id, title FROM books WHERE added_at >= ? ORDER BY added_at DESC LIMIT 200",
                           ((t.get("added") or 0) - 120,))
            for r in row:
                if _norm(r["title"]) and _norm(r["title"]) == _norm(t["title"]):
                    book_id = r["id"]
                    break
        if book_id:
            t["import_state"], t["book_id"] = "imported", book_id
        elif name and name in pending:
            t["import_state"] = "waiting"
        elif name and any(r.get("error") and r["file"] == name for r in recent):
            t["import_state"] = "failed"
            t["import_error"] = next(r["error"] for r in recent if r.get("error") and r["file"] == name)
        elif _time.time() - float(t.get("finished") or t.get("added") or 0) > grace:
            t["import_state"] = "missing"
        else:
            t["import_state"] = "importing"
    return tasks
