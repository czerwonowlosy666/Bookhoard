"""Flask application: auth, JSON API for the web UI, file/cover serving."""
import io
import logging
import os
import tempfile
import time
from pathlib import Path

from urllib.parse import quote

from flask import Blueprint, Flask, Response, abort, g, jsonify, redirect, request, send_file, send_from_directory
from werkzeug.utils import secure_filename

from . import annas, author_books, authors, backup, covers, marks, pseudonyms, reading, users, kepub, duplicates, kosync, series, settings, shelfmark, db, ebookmeta, libgen, library, lubimyczytac, opds, repair, tagsync
from . import googlebooks, hardcover, openlibrary, providers  # noqa: F401  (metadata sources)
from .config import config

log = logging.getLogger("bookhoard")
api = Blueprint("api", __name__)
STATIC = Path(__file__).parent / "static"


# ------------------------------------------------------------------ auth

SESSION_COOKIE = "bookhoard_session"
PUBLIC = ("/healthz", "/manifest.webmanifest", "/favicon.ico", "/login", "/api/login", "/sw.js", "/setup", "/api/setup")
# Anna's Archive / LibGen / Shelfmark: only when downloads are turned on
DOWNLOAD_PATHS = ("/api/aa/", "/api/downloads", "/api/shelfmark/")
# what a non-admin may change; everything else that isn't a read is for admins
USER_WRITES = ("/api/shelves", "/api/reading", "/api/me", "/api/logout")
ADMIN_READS = ("/api/settings", "/api/backup", "/api/users", "/api/maintenance", "/api/shelfmark", "/api/ingest",
               "/api/downloads", "/api/duplicates", "/api/kepub")


def current_user() -> dict:
    return g.user


def uid() -> int:
    return g.user["id"]


def _client_ip() -> str:
    return request.remote_addr or "?"


def _resolve_user() -> dict | None:
    if not users.auth_required():
        # no password anywhere: open only when asked for (OPEN_ACCESS); otherwise /setup comes first
        return users.first_admin() if config.OPEN_ACCESS else None
    u = users.from_session(request.cookies.get(SESSION_COOKIE))
    if u:
        return u
    auth = request.authorization
    if auth and auth.username:
        if users.locked_out(_client_ip(), auth.username):
            return None
        u = users.check(auth.username, auth.password or "")
        users.note_attempt(_client_ip(), auth.username, ok=bool(u))
        return u
    return None


def _require_auth():
    p = request.path
    if p.startswith("/kosync/"):
        return None  # KOReader sync has its own headers (x-auth-user / x-auth-key)
    if p in PUBLIC or p.startswith("/static/"):
        g.user = None
        return None
    if users.needs_setup():
        if p.startswith("/api/") and request.headers.get("X-Bookhoard") == "1":
            return jsonify({"error": "Create the admin account first", "setup": True}), 401
        if request.method == "GET" and "text/html" in request.headers.get("Accept", "") and not p.startswith("/opds"):
            return redirect("/setup")
        return Response("Bookhoard isn't set up yet – open it in a web browser to create the admin account.", 503)
    u = _resolve_user()
    if not u:
        if p.startswith("/api/") and request.headers.get("X-Bookhoard") == "1":
            return jsonify({"error": "Not logged in", "login": True}), 401  # the web app shows its login page
        if request.method == "GET" and "text/html" in request.headers.get("Accept", "") and not p.startswith("/opds"):
            return redirect("/login?next=" + quote(request.full_path.rstrip("?")))
        return Response("Authentication required", 401,  # OPDS readers, scripts: Basic auth
                        {"WWW-Authenticate": f'Basic realm="{config.APP_NAME}", charset="UTF-8"'})
    g.user = u
    if not config.DOWNLOADS_ENABLED and p.startswith(DOWNLOAD_PATHS):
        return jsonify({"error": "Downloads are turned off (Settings → Downloads).", "downloads_off": True}), 403
    if not u["is_admin"]:
        write = request.method not in ("GET", "HEAD", "OPTIONS")
        if (write and not p.startswith(USER_WRITES)) or (not write and p.startswith(ADMIN_READS)):
            return jsonify({"error": "Only an admin can do that."}), 403
    return None


@api.post("/api/login")
def login():
    d = request.get_json(silent=True) or request.form
    name = d.get("username", "")
    if users.locked_out(_client_ip(), name):
        return jsonify({"error": "Too many failed attempts – try again in 15 minutes.", "locked": True}), 429
    u = users.check(name, d.get("password", ""))
    users.note_attempt(_client_ip(), name, ok=bool(u))
    if not u:
        time.sleep(0.6)  # slow down guessing
        return jsonify({"error": "Wrong user name or password."}), 401
    resp = jsonify({"user": users.public(u)})
    resp.set_cookie(SESSION_COOKIE, users.new_session(u["id"]), max_age=users.SESSION_DAYS * 86400,
                    httponly=True, samesite="Lax", secure=request.is_secure)
    return resp


@api.post("/api/setup")
def setup():
    """First run: name the admin account and give it a password (only while no password exists)."""
    if not users.needs_setup():
        return jsonify({"error": "Already set up – log in instead."}), 409
    d = request.get_json(silent=True) or request.form
    try:
        u = users.setup_admin(d.get("username", ""), d.get("password", ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    resp = jsonify({"user": users.public(u)})
    resp.set_cookie(SESSION_COOKIE, users.new_session(u["id"]), max_age=users.SESSION_DAYS * 86400,
                    httponly=True, samesite="Lax", secure=request.is_secure)
    return resp


@api.post("/api/logout")
def logout():
    users.end_session(request.cookies.get(SESSION_COOKIE))
    resp = jsonify({"ok": True})
    resp.delete_cookie(SESSION_COOKIE)
    return resp


@api.get("/api/me")
def me():
    return jsonify({**users.public(g.user), "auth": users.auth_required()})


@api.put("/api/me/password")
def my_password():
    d = request.get_json(force=True) or {}
    if users.auth_required() and not users.check(g.user["username"], d.get("current", "")):
        return jsonify({"error": "The current password is wrong."}), 400
    try:
        users.set_password(uid(), d.get("password", ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True})


@api.get("/api/users")
def users_list():
    return jsonify(users.listing())


@api.post("/api/users")
def users_create():
    d = request.get_json(force=True) or {}
    try:
        return jsonify(users.create(d.get("username", ""), d.get("password", ""), bool(d.get("is_admin"))))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@api.patch("/api/users/<int:user_id>")
def users_update(user_id: int):
    d = request.get_json(force=True) or {}
    try:
        return jsonify(users.update(user_id, d.get("is_admin"), d.get("password") or None))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@api.delete("/api/users/<int:user_id>")
def users_delete(user_id: int):
    if user_id == uid():
        return jsonify({"error": "You can't delete yourself."}), 400
    try:
        users.delete(user_id)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True})


# ------------------------------------------------------------------ helpers

def _book_or_404(book_id: int) -> dict:
    b = db.get_book(book_id)
    if not b:
        abort(404)
    return b


def _with_shelves(b: dict) -> dict:
    b["shelves"] = db.shelves_for_book(b["id"], uid())
    b["reading"] = reading.get(uid(), b["id"])
    b["mine"] = marks.get(uid(), b["id"])
    b["files"] = [{k: f[k] for k in ("id", "format", "size", "file_path")} for f in db.list_files(b["id"])]
    return b


# ------------------------------------------------------------------ books

@api.get("/api/stats")
def stats():
    return jsonify({**db.stats(), "app_name": config.APP_NAME,
                    "aa_api_key": bool(config.AA_API_KEY),
                    "aa_default_lang": config.AA_DEFAULT_LANG,
                    "aa_default_ext": config.AA_DEFAULT_EXT,
                    "search_source": config.SEARCH_SOURCE,
                    "shelfmark_url": config.SHELFMARK_URL,
                    "write_cover_to_files": config.WRITE_COVER_TO_FILES,
                    "show_missing_volumes": config.SHOW_MISSING_VOLUMES,
                    "show_missing_author_books": config.SHOW_MISSING_AUTHOR_BOOKS,
                    "shelfmark": shelfmark.enabled() and config.DOWNLOADS_ENABLED,
                    "downloads": config.DOWNLOADS_ENABLED, "metadata": providers.info()})


@api.get("/api/ingest")
def ingest_status():
    pending = [p.name for p in library._ingest_candidates()]
    return jsonify({"pending": pending[:50], "pending_count": len(pending),
                    "recent": list(library.recent_ingest),
                    "shelfmark_url": config.SHELFMARK_URL})


@api.get("/api/settings")
def get_settings():
    return jsonify(settings.current())


@api.put("/api/settings")
def put_settings():
    try:
        return jsonify(settings.save(request.get_json(silent=True) or {}))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@api.post("/api/settings/hardcover-test")
def hardcover_test():
    """Check a Hardcover token – the one typed in (not saved yet) or the saved one."""
    typed = ((request.get_json(silent=True) or {}).get("token") or "").strip()
    try:
        return jsonify(hardcover.test(typed or None))
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@api.delete("/api/settings")
def reset_settings():
    return jsonify(settings.reset(request.args.get("key") or None))


@api.get("/api/backup")
def get_backup():
    data = backup.export_bytes()
    name = f"bookhoard-backup-{time.strftime('%Y%m%d-%H%M')}.zip"
    return Response(data, mimetype="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api.post("/api/backup/restore")
def post_restore():
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "No file uploaded"}), 400
    try:
        return jsonify(backup.restore(f.stream))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@api.get("/api/shelfmark/sources")
def shelfmark_sources():
    return jsonify(shelfmark.check())


@api.get("/api/shelfmark/search")
def shelfmark_search():
    a = request.args
    q = a.get("q", "").strip()
    author, title = a.get("author", "").strip(), a.get("title", "").strip()
    if not (q or author or title):
        return jsonify({"results": [], "errors": []})
    try:
        return jsonify(shelfmark.search(q, lang=a.get("lang") or None, ext=a.get("ext") or None,
                                        source=a.get("source") or None, author=author or None,
                                        title=title or None, sort=a.get("sort") or None,
                                        content=a.get("content") or None))
    except shelfmark.ShelfmarkError as e:
        return jsonify({"error": str(e)}), 502


@api.post("/api/shelfmark/download")
def shelfmark_download():
    token = (request.get_json(silent=True) or {}).get("token", "")
    try:
        return jsonify(shelfmark.download(token) or {"status": "queued"})
    except shelfmark.ShelfmarkError as e:
        return jsonify({"error": str(e)}), 502


@api.get("/api/shelfmark/status")
def shelfmark_status():
    try:
        return jsonify({"tasks": shelfmark.annotate_imports(shelfmark.status()),
                        "ingest_dir": str(config.INGEST_DIR)})
    except shelfmark.ShelfmarkError as e:
        return jsonify({"tasks": [], "error": str(e)})


@api.post("/api/shelfmark/tasks/<path:task_id>/retry")
def shelfmark_retry(task_id):
    try:
        return jsonify(shelfmark.retry(task_id) or {})
    except shelfmark.ShelfmarkError as e:
        return jsonify({"error": str(e)}), 502


@api.post("/api/shelfmark/hide")
def shelfmark_hide():
    data = request.get_json(silent=True) or {}
    try:
        ids = shelfmark.finished_ids() if data.get("finished") else list(data.get("ids") or [])
        return jsonify({"hidden": shelfmark.hide(ids)})
    except shelfmark.ShelfmarkError as e:
        return jsonify({"error": str(e)}), 502


@api.delete("/api/shelfmark/tasks/<path:task_id>")
def shelfmark_cancel(task_id):
    try:
        return jsonify(shelfmark.cancel(task_id) or {})
    except shelfmark.ShelfmarkError as e:
        return jsonify({"error": str(e)}), 502


@api.get("/api/shelfmark/cover")
def shelfmark_cover():
    try:
        data, ctype = shelfmark.cover(request.args.get("p", ""))
    except Exception:
        abort(404)
    return Response(data, mimetype=ctype, headers={"Cache-Control": "private, max-age=86400"})


@api.post("/api/ingest/scan")
def ingest_scan():
    n = library.scan_ingest_once()
    return jsonify({"imported": n})


def _mark_filters(a) -> dict:
    """The user's own filters: ?status=want|reading|read|none, ?stars=1…5|0 (0 = not rated), ?note=1."""
    st = a.get("status") or None
    if st not in (None, "want", "reading", "read", "none"):
        abort(400)
    stars = a.get("stars") or None
    if stars is not None and stars not in ("0", "1", "2", "3", "4", "5"):
        abort(400)
    return {"user_id": uid(), "status": st, "stars": stars, "note": a.get("note") == "1"}


@api.get("/api/books")
def list_books():
    a = request.args
    books, total = db.search_books(
        q=a.get("q", "").strip(), author=a.get("author") or None, series=a.get("series") or None,
        tag=a.get("tag") or None, sort=a.get("sort", "added"),
        shelf=_own_shelf_id(a.get("shelf", type=int)), limit=min(a.get("limit", 60, type=int), 500),
        offset=a.get("offset", 0, type=int), no_cover=a.get("nocover") == "1", **_mark_filters(a))
    mine = marks.for_books(uid(), [b["id"] for b in books])
    for b in books:
        b.pop("description", None)
        b["mine"] = mine.get(b["id"])
    return jsonify({"total": total, "books": books})


@api.get("/api/books/ids")
def list_book_ids():
    """Ids of every book matching the same filters as /api/books ("Select all")."""
    a = request.args
    books, _ = db.search_books(
        q=a.get("q", "").strip(), author=a.get("author") or None, series=a.get("series") or None,
        tag=a.get("tag") or None, shelf=_own_shelf_id(a.get("shelf", type=int)), limit=1_000_000,
        no_cover=a.get("nocover") == "1", **_mark_filters(a))
    return jsonify({"ids": [b["id"] for b in books]})


_embed_job = {"running": False, "done": 0, "total": 0, "written": 0, "kept": 0, "skipped": 0, "failed": 0}


@api.get("/api/books/covers/embed")
def embed_covers_status():
    return jsonify(_embed_job)


@api.post("/api/books/covers/embed")
def embed_covers_bulk():
    """Write the covers Bookhoard shows into the EPUB/KEPUB files of many books (background job)."""
    import threading
    d = request.get_json(force=True) or {}
    ids = [int(x) for x in d.get("book_ids") or []]
    force = bool(d.get("force"))
    if _embed_job["running"]:
        return jsonify(_embed_job)
    _embed_job.update(running=True, done=0, total=len(ids), written=0, kept=0, skipped=0, failed=0)

    def run():
        try:
            for bid in ids:
                try:
                    p = library.cover_file(bid)
                    if not db.get_book(bid) or not p.exists():
                        _embed_job["skipped"] += 1  # no cover in Bookhoard
                    else:
                        r = library.embed_cover(bid, p.read_bytes(), force=force)
                        if r["written"]:
                            _embed_job["written"] += 1
                        elif r["kept"]:
                            _embed_job["kept"] += 1  # the file's own cover is sharper
                        else:
                            _embed_job["skipped"] += 1  # no EPUB/KEPUB file
                except Exception:
                    log.exception("embedding the cover of book %s failed", bid)
                    _embed_job["failed"] += 1
                _embed_job["done"] += 1
        finally:
            _embed_job["running"] = False

    threading.Thread(target=run, name="embed-covers", daemon=True).start()
    return jsonify(_embed_job)


@api.get("/api/books/<int:book_id>")
def get_book(book_id: int):
    return jsonify(_with_shelves(_book_or_404(book_id)))


@api.patch("/api/books/<int:book_id>")
def edit_book(book_id: int):
    old = _book_or_404(book_id)
    data = request.get_json(force=True) or {}
    if "authors" in data and isinstance(data["authors"], str):
        data["authors"] = [x.strip() for x in data["authors"].split("&") if x.strip()]
    if "author_sort" in data:
        data["author_sort"] = (data["author_sort"] or "").strip()
        # authors changed but the sort field still holds the old value → recompute it
        if "authors" in data and data["authors"] != old["authors"] and \
                data["author_sort"] == (old.get("author_sort") or ""):
            data["author_sort"] = ""
        if not data["author_sort"]:
            data["author_sort"] = db.authors_sort(data.get("authors", old["authors"]))
    if "tags" in data and isinstance(data["tags"], str):
        data["tags"] = [x.strip() for x in data["tags"].split(",") if x.strip()]
    for num in ("series_index", "rating", "pages"):
        if num in data:
            try:
                data[num] = float(data[num]) if data[num] not in ("", None) else None
            except (TypeError, ValueError):
                data[num] = None
    if data.get("title"):
        data["sort_title"] = library.sort_title(data["title"])
    data["meta_status"] = "manual"
    db.update_book(book_id, data)
    book = db.get_book(book_id)
    library.write_back(book)
    return jsonify(_with_shelves(db.get_book(book_id)))


@api.delete("/api/books/<int:book_id>")
def remove_book(book_id: int):
    _book_or_404(book_id)
    library.delete_book(book_id, delete_file=request.args.get("keep_file") != "1")
    return jsonify({"ok": True})


@api.get("/api/books/<int:book_id>/cover")
def cover(book_id: int):
    path = library.cover_file(book_id)
    if not path.exists():
        abort(404)
    if request.args.get("thumb"):
        from PIL import Image
        img = Image.open(path)
        img.thumbnail((300, 450))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
        buf.seek(0)
        resp = send_file(buf, mimetype="image/jpeg")
    else:
        resp = send_file(path, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "public, max-age=604800"
    return resp


# ------------------------------------------------------------------ cover editing

@api.post("/api/books/<int:book_id>/cover")
def set_cover(book_id: int):
    """New cover from an uploaded image, an image URL, or the book's own file."""
    _book_or_404(book_id)
    fields: dict = {}
    d0 = request.get_json(force=True, silent=True) or {}
    raw = request.form.get("embed", d0.get("embed"))
    embed = None if raw is None else str(raw).lower() in ("1", "true", "yes", "on")
    if "file" in request.files:
        fields = library.set_cover(book_id, request.files["file"].read(), embed)
        if not fields:
            return jsonify({"error": "That file isn't an image Bookhoard can read."}), 400
    else:
        d = request.get_json(force=True, silent=True) or {}
        if d.get("lc_url") and "lubimyczytac.pl/ksiazka/" in d["lc_url"]:
            # full-size cover from the book's own page (search results only have thumbnails)
            try:
                big = lubimyczytac.fetch_book(d["lc_url"]).get("cover_url")
            except Exception:
                big = None
            for u in (big, d.get("url")):
                if u:
                    fields = library.download_cover(book_id, u, embed)
                    if fields:
                        break
            if not fields:
                return jsonify({"error": "Couldn't download that cover from lubimyczytac."}), 400
        elif d.get("url"):
            url = d["url"].strip()
            if not url.lower().startswith(("http://", "https://")):
                return jsonify({"error": "The address must start with http:// or https://"}), 400
            fields = library.download_cover(book_id, url, embed)
            if not fields:
                return jsonify({"error": "Couldn't download an image from that address."}), 400
        elif d.get("shelfmark_cover"):
            # a cover from Shelfmark's search results ("/api/shelfmark/cover?p=…")
            from urllib.parse import parse_qs as _pq, urlsplit as _us
            path = (_pq(_us(d["shelfmark_cover"]).query).get("p") or [""])[0]
            try:
                data, _ctype = shelfmark.cover(path)
            except shelfmark.ShelfmarkError as e:
                return jsonify({"error": f"Couldn't get that cover from Shelfmark: {e}. Search again and retry."}), 400
            fields = library.set_cover(book_id, data, embed)
            if not fields:
                return jsonify({"error": "That cover isn't an image Bookhoard can read."}), 400
        elif d.get("from_file"):
            for f in db.list_files(book_id):
                data = ebookmeta.extract_cover(config.LIBRARY_DIR / f["file_path"])
                if data:
                    fields = library.set_cover(book_id, data, embed=False)  # it's already in the file
                    if fields:
                        break
            if not fields:
                return jsonify({"error": "The book's files don't contain a cover."}), 404
        else:
            return jsonify({"error": "Send an image file, a url, or from_file."}), 400
    emb = fields.pop("_embed", None)
    db.update_book(book_id, fields)
    out = _with_shelves(db.get_book(book_id))
    if emb is not None:
        out["embed"] = emb
    return jsonify(out)


@api.post("/api/books/<int:book_id>/cover/embed")
def embed_current_cover(book_id: int):
    """Write the cover Bookhoard shows into the book's EPUB/KEPUB files."""
    _book_or_404(book_id)
    p = library.cover_file(book_id)
    if not p.exists():
        return jsonify({"error": "This book has no cover yet."}), 404
    r = library.embed_cover(book_id, p.read_bytes(), force=True)
    if not r["written"]:
        return jsonify({"error": "No EPUB/KEPUB file to put the cover into."}), 400
    return jsonify({"files": r["written"]})


@api.delete("/api/books/<int:book_id>/cover")
def remove_cover(book_id: int):
    _book_or_404(book_id)
    library.cover_file(book_id).unlink(missing_ok=True)
    db.update_book(book_id, {"cover": None, "cover_color": None})
    return jsonify(_with_shelves(db.get_book(book_id)))


@api.get("/api/books/<int:book_id>/cover/candidates")
def cover_candidates(book_id: int):
    """Cover candidates from lubimyczytac (several editions), Google Books and Open Library."""
    from concurrent.futures import ThreadPoolExecutor
    b = _book_or_404(book_id)
    q = request.args.get("q") or None
    src = request.args.get("source") or "all"

    def lc():
        found = lubimyczytac.candidates(b["title"], b["authors"], q, index=b.get("series_index"))
        return [{"source": "lubimyczytac", "label": "lubimyczytac", "title": c["title"], "authors": c["authors"],
                 "cover_url": c["cover_url"], "url": c["url"], "score": c.get("score"), "isbn": c.get("isbn")}
                for c in found if c.get("cover_url")][:10]
    def sm():
        """Covers of the matching releases on Anna's Archive (through Shelfmark) – Polish ones first."""
        if not config.DOWNLOADS_ENABLED:
            return []
        if q:
            r = shelfmark.search(q)
        else:
            author = (b.get("authors") or [""])[0]
            r = shelfmark.search("", title=lubimyczytac._search_title(b["title"]), author=author)
        res = [x for x in r.get("results") or [] if x.get("cover_url")]
        res.sort(key=lambda x: 0 if (x.get("lang") or "").lower() in ("pl", "polish", "polski") else 1)
        seen, out = set(), []
        for x in res:
            if x["cover_url"] in seen:
                continue
            seen.add(x["cover_url"])
            out.append({"source": "shelfmark", "label": "Anna's Archive", "title": x["title"],
                        "authors": [x["author"]] if x.get("author") else [], "cover_url": x["cover_url"],
                        "year": " · ".join(v for v in (x.get("year"), x.get("publisher"), (x.get("lang") or "").upper()) if v)})
            if len(out) >= 12:
                break
        return out

    jobs = {"google": lambda: covers.google_books(b, q), "openlibrary": lambda: covers.open_library(b, q)}
    if providers.has("lubimyczytac"):
        jobs["lubimyczytac"] = lc
    if providers.has("hardcover"):
        jobs["hardcover"] = lambda: hardcover.cover_candidates(b["title"], b["authors"], q, index=b.get("series_index"))
    if shelfmark.enabled() and config.DOWNLOADS_ENABLED:
        jobs["shelfmark"] = sm
    if src != "all":
        jobs = {k: v for k, v in jobs.items() if k == src}
    out, errors = [], []
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {k: ex.submit(f) for k, f in jobs.items()}
        for k, fut in futs.items():
            try:
                out += fut.result(timeout=40)
            except Exception as e:
                errors.append(f"{k}: {e}")
    if src in ("all", "eisbn"):
        # e-ISBN by the book's ISBN and by the ISBNs of the closest lubimyczytac editions
        isbns = [b.get("isbn") or ""] + [c["isbn"] for c in out if c.get("source") in ("lubimyczytac", "hardcover")
                                          and c.get("isbn") and (c.get("score") or 0) >= 0.9][:3]
        try:
            out = covers.eisbn([i for i in isbns if i]) + out
        except Exception as e:
            errors.append(f"e-isbn: {e}")
    if not out and errors:
        return jsonify({"error": "; ".join(errors)}), 502
    # e-ISBN (the publisher's own file) first, then the other sources
    return jsonify(out)


@api.get("/api/books/<int:book_id>/file")
@api.get("/download/<int:book_id>/<path:filename>")
@api.get("/download/<int:book_id>/f/<int:file_id>/<path:filename>")
def download(book_id: int, filename: str | None = None, file_id: int | None = None):
    _book_or_404(book_id)
    file_id = file_id or request.args.get("file_id", type=int)
    files = db.list_files(book_id)
    f = next((x for x in files if x["id"] == file_id), None) if file_id else (files[0] if files else None)
    if f is None:
        abort(404)
    path = config.LIBRARY_DIR / f["file_path"]
    if not path.exists():
        abort(404)
    if not os.access(path, os.R_OK):
        return Response(PERMISSION_HINT, 403, mimetype="text/plain")
    return send_file(path, as_attachment=True, download_name=filename or path.name,
                     mimetype=opds.MIME.get(f["format"], "application/octet-stream"))


PERMISSION_HINT = ("Bookhoard isn't allowed to read this file – it belongs to another user (often a library "
                   "copied from Calibre). Restart the Bookhoard container: on start it gives itself access to "
                   "the library (unless FIX_PERMISSIONS=false). Or run on Unraid: "
                   "chown -R nobody:users /mnt/user/books")

# ------------------------------------------------------------------ reader

def _readable_file(book_id: int, kinds=("epub", "kepub")) -> dict | None:
    for f in db.list_files(book_id):
        if f["format"] in kinds and (config.LIBRARY_DIR / f["file_path"]).exists():
            return f
    return None


@api.get("/api/books/<int:book_id>/reader")
def reader_info(book_id: int):
    b = _book_or_404(book_id)
    f = _readable_file(book_id)
    if f:
        try:
            st = ebookmeta.epub_structure(config.LIBRARY_DIR / f["file_path"])
        except PermissionError:
            return jsonify({"error": PERMISSION_HINT}), 403
        except Exception as e:
            return jsonify({"error": f"Can't open this EPUB: {e}"}), 422
        return jsonify({"kind": "epub", "title": b["title"], "file_id": f["id"], **st})
    pdf = _readable_file(book_id, ("pdf",))
    if pdf:
        return jsonify({"kind": "pdf", "title": b["title"], "file_id": pdf["id"],
                        "url": f"/read/{book_id}/pdf"})
    return jsonify({"error": "No EPUB, KEPUB or PDF file to preview."}), 404


READER_CSP = ("default-src 'self' data: blob:; script-src 'none'; object-src 'none'; "
              "style-src 'self' 'unsafe-inline' data:; img-src 'self' data: blob:; font-src 'self' data:")


@api.get("/read/<int:book_id>/pdf")
def read_pdf(book_id: int):
    f = _readable_file(book_id, ("pdf",))
    if not f:
        abort(404)
    resp = send_file(config.LIBRARY_DIR / f["file_path"], mimetype="application/pdf")
    resp.headers["Content-Disposition"] = "inline"
    return resp


@api.get("/read/<int:book_id>/<path:inner>")
def read_member(book_id: int, inner: str):
    """A file from inside the book's EPUB (chapter, CSS, image, font) – scripts disabled."""
    import mimetypes
    f = _readable_file(book_id)
    if not f:
        abort(404)
    data = ebookmeta.epub_member(config.LIBRARY_DIR / f["file_path"], inner)
    if data is None:
        abort(404)
    mime = mimetypes.guess_type(inner)[0] or "application/octet-stream"
    if inner.lower().endswith((".xhtml", ".html", ".htm")):
        mime = "application/xhtml+xml" if inner.lower().endswith(".xhtml") else "text/html"
    resp = Response(data, mimetype=mime)
    resp.headers["Content-Security-Policy"] = READER_CSP
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


@api.delete("/api/books/<int:book_id>/files/<int:file_id>")
def remove_format(book_id: int, file_id: int):
    _book_or_404(book_id)
    remains = library.delete_file(book_id, file_id, delete_from_disk=request.args.get("keep_file") != "1")
    return jsonify(_with_shelves(db.get_book(book_id)) if remains else {"deleted": True})


@api.post("/api/books/merge")
def merge_selected():
    """Merge hand-picked books into one entry (the one with the best metadata is kept)."""
    d = request.get_json(force=True) or {}
    ids = [int(x) for x in d.get("book_ids", [])]
    books = [b for b in (db.get_book(i) for i in ids) if b]
    if len(books) < 2:
        return jsonify({"error": "Select at least two books to merge."}), 400
    books.sort(key=library._keeper_rank)
    if d.get("keep"):  # the user picked the entry to keep
        books.sort(key=lambda b: b["id"] != int(d["keep"]))
    for other in books[1:]:
        library.merge_books(books[0]["id"], other["id"])
    keeper = db.get_book(books[0]["id"])
    library.write_back(keeper)
    return jsonify(_with_shelves(keeper))


@api.get("/api/maintenance/repair")
def repair_plan():
    books, ignored = repair.scan()
    if request.args.get("ignored"):
        return jsonify({"books": ignored})
    return jsonify({"books": books, "tag_case": repair.tag_case_duplicates(), "ignored": len(ignored)})


@api.post("/api/maintenance/repair/ignore")
def repair_ignore():
    d = request.get_json(force=True) or {}
    ids = [int(x) for x in d.get("book_ids") or []]
    return jsonify({"changed": repair.ignore(ids, on=d.get("ignore", True) is not False)})


@api.post("/api/maintenance/repair")
def repair_apply():
    d = request.get_json(force=True) or {}
    ids = [int(x) for x in d["book_ids"]] if d.get("book_ids") is not None else None
    if ids == [] and d.get("tags_only"):
        return jsonify({"restored": 0, "split": 0, "merged": 0, "tags": db.merge_tag_case()})
    return jsonify(repair.apply(ids))


@api.post("/api/maintenance/merge-formats")
def merge_formats():
    return jsonify({"merged": library.merge_duplicates()})


@api.post("/api/upload")
def upload():
    files = request.files.getlist("files")
    ids = []
    for f in files:
        name = secure_filename(f.filename or "") or "upload"
        # keep non-ASCII names readable (secure_filename strips Polish letters)
        ext = Path(f.filename or "").suffix.lower()
        stem = library.safe_name(Path(f.filename or name).stem)
        tmpdir = Path(tempfile.mkdtemp(dir=config.DATA_DIR))
        dest = tmpdir / f"{stem}{ext}"
        f.save(dest)
        try:
            bid = library.import_file(dest, move=True)
            if bid:
                ids.append(bid)
        finally:
            dest.unlink(missing_ok=True)
            tmpdir.rmdir()
    return jsonify({"imported": ids})


@api.get("/api/books/<int:book_id>/related")
def related(book_id: int):
    b = _book_or_404(book_id)
    series = []
    if b.get("series"):
        series, _ = db.search_books(series=b["series"], sort="series", limit=100)
    by_author = []
    if b["authors"]:
        books, _ = db.search_books(author=b["authors"][0], sort="series", limit=60)
        ids = {x["id"] for x in series} | {book_id}
        by_author = [x for x in books if x["id"] not in ids][:24]
    for x in series + by_author:
        x.pop("description", None)
    return jsonify({"series": series, "by_author": by_author})


# ------------------------------------------------------------------ authors

@api.get("/api/authors")
def authors_list():
    return jsonify({"authors": authors.listing(), "job": authors.job_status(), "todo": len(authors._todo())})


@api.get("/api/authors/profile")
def author_profile():
    name = db.display_name(request.args.get("name", ""))
    if not name:
        abort(400)
    a = authors.ensure(name)
    if request.args.get("fetch") == "1" and (a["status"] == "none" or (not a.get("photo") and not a.get("photo_checked"))):
        a = authors.refresh(name, lc=a["status"] == "none")
    elif request.args.get("fetch") == "1" and not a.get("pseudonyms_checked") and not a.get("pseudonyms_manual"):
        try:
            pseudonyms.lookup(name)
        except Exception as e:
            log.info("pseudonym lookup failed for %s: %s", name, e)
        a = authors.get(name)
    books, total = db.search_books(author=name, sort="series", limit=500)
    for x in books:
        x.pop("description", None)
    return jsonify({**a, "books": books, "total": total, "sort": db.author_sort_name(name),
                    **_pen_names(name, {b["id"] for b in books})})


def _pen_names(name: str, shown: set[int]) -> dict:
    """The author's pen names with the books published under them (also shown on this page), and
    – for a pen name – the real author(s)."""
    pens = []
    for p in pseudonyms.of(name):
        pen = db.display_name(p)
        pbooks = [b for b in db.search_books(author=pen, sort="series", limit=500)[0] if b["id"] not in shown]
        for x in pbooks:
            x.pop("description", None)
        pens.append({"name": pen, "books": pbooks})
    return {"pseudonyms": pens, "real_names": pseudonyms.real_authors(name),
            "pseudonyms_manual": bool((authors.get(name) or {}).get("pseudonyms_manual"))}


@api.put("/api/authors/pseudonyms")
def author_pseudonyms():
    d = request.get_json(force=True) or {}
    name = db.display_name(d.get("name", ""))
    if not name:
        abort(400)
    if d.get("auto"):  # back to the automatic list
        db.execute("UPDATE authors SET pseudonyms_manual = 0, pseudonyms_checked = NULL WHERE name = ?", (name,))
        pseudonyms.lookup(name)
    else:
        names = d.get("pseudonyms") or []
        if isinstance(names, str):
            names = names.split(",")
        pseudonyms.set_manual(name, [str(x) for x in names][:30])
    return jsonify(_pen_names(name, set()))


@api.post("/api/authors/refresh")
def author_refresh():
    name = (request.get_json(force=True) or {}).get("name", "")
    if not name:
        abort(400)
    return jsonify(authors.refresh(name))


@api.get("/api/authors/missing")
def author_missing():
    name = db.display_name(request.args.get("name", ""))
    if not name:
        abort(400)
    return jsonify(author_books.missing(name, refresh=request.args.get("refresh") == "1"))


@api.post("/api/authors/photo")
def author_set_photo():
    """Your own picture for an author: an uploaded image or an image address."""
    name = request.form.get("name") or (request.get_json(silent=True) or {}).get("name", "")
    if not name:
        abort(400)
    if "file" in request.files:
        data = request.files["file"].read()
    else:
        url = ((request.get_json(silent=True) or {}).get("url") or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            return jsonify({"error": "The address must start with http:// or https://"}), 400
        from . import portraits
        data = portraits.download(url)
        if not data:
            return jsonify({"error": "Couldn't download an image from that address."}), 400
    a = authors.set_photo(db.display_name(name), data)
    if not a:
        return jsonify({"error": "That file isn't an image Bookhoard can read."}), 400
    return jsonify(a)


@api.post("/api/authors/fetch-all")
def authors_fetch_all():
    return jsonify(authors.fetch_all_missing())


@api.get("/api/authors/<int:author_id>/photo")
def author_photo(author_id: int):
    rows = db.query("SELECT photo FROM authors WHERE id = ?", (author_id,))
    if not rows or not rows[0][0]:
        abort(404)
    path = authors.photo_dir() / rows[0][0]
    if not path.exists():
        abort(404)
    resp = send_file(path, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@api.get("/api/series")
def series_list():
    data = db.series_list()
    if config.SHOW_MISSING_VOLUMES:
        totals = series.known_totals()
        for s_ in data:
            if s_["name"] in totals:
                s_["total"] = totals[s_["name"]]
    return jsonify(data)


@api.get("/api/series/missing")
def series_missing():
    name = request.args.get("name", "").strip()
    if not name:
        abort(400)
    return jsonify(series.missing(name, refresh=request.args.get("refresh") == "1"))


@api.get("/api/facets/<kind>")
def facets(kind: str):
    if kind not in ("authors", "series", "tags", "publisher", "translator", "language"):
        abort(404)
    return jsonify([{"name": n, "count": c} for n, c in db.facet(kind)])


@api.post("/api/tags/rename")
def tag_rename():
    data = request.get_json(force=True) or {}
    n = db.rename_tag(data.get("old", ""), (data.get("new") or "").strip())
    return jsonify({"changed": n})


@api.post("/api/tags/capitalize")
def tags_capitalize():
    return jsonify({"renamed": db.capitalize_tags()})


@api.get("/api/tags/non-genres")
def non_genre_tags():
    from .genres import is_genre
    return jsonify([{"name": n, "count": c} for n, c in db.facet("tags") if not is_genre(n)])


@api.post("/api/tags/remove")
def remove_tags():
    names = (request.get_json(force=True) or {}).get("names", [])
    books = 0
    for n in names:
        books += db.rename_tag(n, "")
    return jsonify({"removed": len(names), "books": books})


@api.get("/api/tags/sync")
def tag_sync_status():
    return jsonify(tagsync.status())


@api.post("/api/tags/sync")
def tag_sync_start():
    d = request.get_json(force=True) or {}
    ids = [int(x) for x in d.get("book_ids") or []] or None
    try:
        return jsonify(tagsync.start(mode=d.get("mode", "replace"), book_ids=ids,
                                     match_unmatched=bool(d.get("match_unmatched", True)),
                                     review=bool(d.get("review", True)),
                                     covers=bool(d.get("covers", False)), tags=bool(d.get("tags", True))))
    except (RuntimeError, ValueError) as e:
        return jsonify({"error": str(e)}), 409


@api.post("/api/tags/sync/cancel")
def tag_sync_cancel():
    tagsync.cancel()
    return jsonify({"ok": True})


@api.post("/api/tags/sync/apply")
def tag_sync_apply():
    d = request.get_json(force=True) or {}
    ids = [int(x) for x in d["book_ids"]] if d.get("book_ids") is not None else None
    try:
        if d.get("block"):
            from . import genres
            genres.block([str(x) for x in d["block"]])
        return jsonify({"applied": tagsync.apply(ids, d.get("tags"))})
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 409


@api.post("/api/rescan")
def rescan():
    return jsonify({"ingested": library.scan_ingest_once(), "found": library.scan_library_once()})


# ------------------------------------------------------------------ metadata (lubimyczytac)

@api.post("/api/tags/block")
def tags_block():
    from . import genres
    d = request.get_json(silent=True) or {}
    return jsonify({"blocked": genres.block([str(x) for x in d.get("tags") or []])})


@api.get("/api/books/<int:book_id>/lc/candidates")
def lc_candidates(book_id: int):
    b = _book_or_404(book_id)
    try:
        return jsonify(providers.candidates(b["title"], b["authors"], request.args.get("q") or None,
                                            index=b.get("series_index"), source=request.args.get("source") or None))
    except Exception as e:
        return jsonify({"error": str(e)}), 502


@api.get("/api/lc/book")
def lc_book():
    url = request.args.get("url", "")
    if not providers.name_of(url):
        abort(400)
    try:
        return jsonify(providers.fetch(url))
    except Exception as e:
        return jsonify({"error": str(e)}), 502


@api.post("/api/books/<int:book_id>/lc/apply")
def lc_apply(book_id: int):
    _book_or_404(book_id)
    data = request.get_json(force=True) or {}
    try:
        meta = data.get("meta") or providers.fetch(data["url"])
    except Exception as e:
        return jsonify({"error": str(e)}), 502
    if data.get("block"):
        from . import genres
        genres.block([str(x) for x in data["block"]])
    book = library.apply_metadata(book_id, meta, status="matched", fields=data.get("fields"))
    return jsonify(_with_shelves(book))


@api.post("/api/lc/match-all")
def lc_match_all():
    import threading
    ids = [r[0] for r in db.query("SELECT id FROM books WHERE meta_status = 'none'")]

    def run():
        for i in ids:
            library.auto_match(i)

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"queued": len(ids)})


# ------------------------------------------------------------------ shelves

def _own_shelf_id(shelf_id: int | None) -> int | None:
    """A shelf filter may only name the user's own shelf."""
    if shelf_id is None:
        return None
    s = db.get_shelf(shelf_id)
    if not s or s.get("user_id") != uid():
        abort(404)
    return shelf_id


@api.get("/api/shelves")
def shelves():
    return jsonify(db.list_shelves(uid()))


@api.post("/api/shelves")
def create_shelf():
    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    if db.query("SELECT 1 FROM shelves WHERE name = ? AND user_id = ?", (name, uid())):
        return jsonify({"error": "a shelf with this name already exists"}), 409
    sid = db.create_shelf(name, data.get("description", ""), data.get("color", ""), data.get("icon", ""), uid())
    if data.get("tags"):
        db.update_shelf(sid, tags=data["tags"])
    return jsonify(db.get_shelf(sid))


@api.patch("/api/shelves/<int:shelf_id>")
def edit_shelf(shelf_id: int):
    _own_shelf_id(shelf_id)
    data = request.get_json(force=True) or {}
    if "order" in data:
        db.reorder_shelf(shelf_id, [int(x) for x in data.pop("order")])
    db.update_shelf(shelf_id, **data)
    return jsonify(db.get_shelf(shelf_id))


@api.delete("/api/shelves/<int:shelf_id>")
def del_shelf(shelf_id: int):
    _own_shelf_id(shelf_id)
    db.delete_shelf(shelf_id)
    return jsonify({"ok": True})


@api.post("/api/shelves/<int:shelf_id>/books")
def shelf_add(shelf_id: int):
    _own_shelf_id(shelf_id)
    data = request.get_json(force=True) or {}
    for bid in data.get("book_ids", []):
        db.add_to_shelf(shelf_id, int(bid))
    return jsonify({"ok": True})


@api.delete("/api/shelves/<int:shelf_id>/books/<int:book_id>")
def shelf_remove(shelf_id: int, book_id: int):
    _own_shelf_id(shelf_id)
    db.remove_from_shelf(shelf_id, book_id)
    return jsonify({"ok": True})


# ------------------------------------------------------------------ reading progress & statistics

def _reading_books(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        b = db.get_book(r["book_id"])
        if b:
            b.pop("description", None)
            out.append({**b, "reading": {"percentage": r["percentage"], "updated_at": r["updated_at"],
                                         "device": r.get("device")}})
    return out


@api.get("/api/reading")
def reading_list():
    return jsonify({"in_progress": _reading_books(reading.in_progress(uid(), request.args.get("limit", 30, type=int))),
                    "finished": sorted(reading.finished_ids(uid()))})


@api.put("/api/reading/<int:book_id>")
def reading_put(book_id: int):
    d = request.get_json(force=True) or {}
    if "finished" in d:
        r = reading.set_finished(uid(), book_id, bool(d["finished"]))
    else:
        try:
            pct = float(d.get("percentage"))
        except (TypeError, ValueError):
            return jsonify({"error": "percentage (0–1) required"}), 400
        r = reading.update(uid(), book_id, pct, source="web", device=d.get("device") or "Bookhoard")
    return jsonify(r or {})


@api.get("/api/reading/marks")
def marks_counts():
    return jsonify(marks.counts(uid()))


@api.put("/api/reading/marks/<int:book_id>")
def marks_put(book_id: int):
    """The user's status / stars (1–10 = half stars) / note for one book. Choosing "read" here also
    marks the book finished (statistics, Continue reading), as the old "Mark as read" button did."""
    d = request.get_json(force=True) or {}
    kw = {k: d[k] for k in ("status", "rating", "note") if k in d}
    _book_or_404(book_id)
    if "status" in kw:
        r = reading.get(uid(), book_id)
        if kw["status"] == "read" and not (r and r["finished"]):
            reading.set_finished(uid(), book_id, True)
        elif kw["status"] not in ("read", None) and r and r["finished"]:
            reading.set_finished(uid(), book_id, False)
    try:
        m = marks.update(uid(), book_id, **kw)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({**m, "reading": reading.get(uid(), book_id)})


@api.put("/api/reading/marks")
def marks_bulk():
    """Set the status of many books (selection). Doesn't touch reading progress or statistics."""
    d = request.get_json(force=True) or {}
    st = d.get("status")
    if st not in (None, "want", "reading", "read", "none"):
        return jsonify({"error": "bad status"}), 400
    return jsonify({"updated": marks.set_status_many(uid(), [int(x) for x in d.get("book_ids") or []], st)})


@api.delete("/api/reading")
def reading_clear():
    ids = request.args.get("books")
    reading.clear(uid(), [int(x) for x in ids.split(",")] if ids else None)
    return jsonify({"ok": True})


@api.get("/api/reading/stats")
def reading_stats():
    return jsonify(reading.stats(uid(), request.args.get("year", type=int)))


@api.get("/api/reading/wrapped")
def reading_wrapped():
    return jsonify(reading.wrapped(uid(), request.args.get("year", type=int)))


@api.put("/api/reading/goal")
def reading_goal():
    d = request.get_json(force=True) or {}
    reading.set_goal(uid(), int(d.get("year") or time.localtime().tm_year), int(d.get("books") or 0))
    return jsonify(reading.stats(uid(), int(d.get("year") or time.localtime().tm_year)))


# ------------------------------------------------------------------ duplicates & KEPUB

@api.get("/api/duplicates")
def duplicates_find():
    return jsonify(duplicates.find())


@api.post("/api/duplicates/ignore")
def duplicates_ignore():
    duplicates.ignore([int(x) for x in (request.get_json(force=True) or {}).get("book_ids") or []])
    return jsonify({"ok": True})


@api.get("/api/kepub")
def kepub_status():
    return jsonify(kepub.status())


@api.post("/api/kepub")
def kepub_queue():
    d = request.get_json(force=True) or {}
    if d.get("retry_failed"):
        db.execute("UPDATE kepub_queue SET error = NULL, queued_at = 0")
    n = kepub.enqueue([int(x) for x in d.get("book_ids") or []])
    return jsonify({**kepub.status(), "added": n})


# ------------------------------------------------------------------ Anna's Archive

def _libgen_payload(q: str, lang: str | None, ext: str | None) -> dict:
    r = libgen.search_ex(q, lang=lang, ext=ext)
    out = {"results": r["results"]}
    hidden = r["scanned"] - len(r["results"])
    if (lang or ext) and hidden > 0:
        what = " ".join(x for x in ((ext or "").upper(), f"in “{lang}”" if lang else "") if x)
        out["notice"] = (f"Showing {len(r['results'])} {what} of {r['scanned']}{'+' if r['more'] else ''} LibGen "
                         f"results – {hidden} in other formats/languages were hidden. "
                         "Set format and language to “Any” to see everything.")
    return out


@api.get("/api/aa/search")
def aa_search():
    a = request.args
    q = a.get("q", "").strip()
    if not q:
        return jsonify([])
    lang, ext = a.get("lang") or None, a.get("ext") or None
    source = (a.get("source") or config.SEARCH_SOURCE).lower()
    if source == "libgen":
        try:
            return jsonify({"source": "libgen", **_libgen_payload(q, lang, ext)})
        except Exception as e:
            return jsonify({"error": str(e)}), 502
    try:
        res = annas.search(q, lang=lang, ext=ext, page=a.get("page", 1, type=int))
        for x in res:
            x["source"] = "annas"
        return jsonify({"source": "annas", "results": res})
    except Exception as e:
        if source != "auto":
            return jsonify({"error": str(e)}), 502
        aa_error = str(e)
    try:  # auto: Anna's Archive unavailable → LibGen
        payload = _libgen_payload(q, lang, ext)
        payload["notice"] = (f"Anna's Archive unavailable, showing LibGen results. ({aa_error})"
                             + ((" " + payload["notice"]) if payload.get("notice") else ""))
        return jsonify({"source": "libgen", **payload})
    except Exception as e:
        return jsonify({"error": f"Anna's Archive: {aa_error} | LibGen: {e}"}), 502


@api.get("/api/downloads")
def downloads():
    return jsonify(db.list_downloads())


@api.post("/api/downloads")
def add_download():
    d = request.get_json(force=True) or {}
    md5 = (d.get("md5") or "").lower()
    if d.get("link"):  # "Add by link": any Anna's Archive / LibGen URL or a bare MD5
        md5 = annas.md5_from_text(d["link"]) or ""
        if not md5:
            return jsonify({"error": "No MD5 found in that link. Paste a book page link "
                                     "(…/md5/…) or the 32-character MD5 itself."}), 400
        if db.has_md5(md5):
            return jsonify({"error": "That book is already in your library."}), 409
    if len(md5) != 32:
        return jsonify({"error": "bad md5"}), 400
    dl_id = annas.enqueue(md5, d.get("title", ""), d.get("author", ""), d.get("ext", ""))
    return jsonify({"id": dl_id})


@api.post("/api/downloads/<int:dl_id>/retry")
def retry_download(dl_id: int):
    annas.retry(dl_id)
    return jsonify({"ok": True})


@api.delete("/api/downloads/<int:dl_id>")
def delete_download(dl_id: int):
    db.execute("DELETE FROM downloads WHERE id = ? AND status != 'downloading'", (dl_id,))
    return jsonify({"ok": True})


# ------------------------------------------------------------------ app

def create_app(start_background: bool = True) -> Flask:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config.ensure_dirs()
    db.conn()
    settings.load()
    settings.keep_downloads_for_existing_installs()
    reading.init()
    marks.init()
    kepub.init()
    duplicates.init()
    users.init()
    app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024
    app.before_request(_require_auth)
    app.register_blueprint(api)
    app.register_blueprint(opds.bp)
    app.register_blueprint(kosync.bp)

    @app.get("/login")
    def login_page():
        if users.needs_setup():
            return redirect("/setup")
        if not users.auth_required():
            return redirect("/")
        return send_from_directory(STATIC, "login.html")

    @app.get("/setup")
    def setup_page():
        if not users.needs_setup():
            return redirect("/")
        resp = send_from_directory(STATIC, "setup.html")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(Exception)
    def on_error(e):
        """Show what went wrong instead of a bare 'Internal Server Error' (details also go to the log)."""
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            return e
        log.exception("error on %s %s", request.method, request.path)
        if isinstance(e, PermissionError):
            msg = PERMISSION_HINT
        else:
            msg = f"{type(e).__name__}: {e}"
        if request.path.startswith("/api/"):
            return jsonify({"error": msg}), 500
        return Response(f"Bookhoard error – {msg}\n\nThe full details are in the container log "
                        "(Unraid: Docker → Bookhoard → Logs).", 500, mimetype="text/plain; charset=utf-8")

    @app.get("/healthz")
    def healthz():
        return "ok"

    import hashlib
    import re as _re

    def _asset_version() -> str:
        """Changes with every update: a hash of all files in app/static."""
        h = hashlib.sha1()
        for f in sorted(STATIC.rglob("*")):
            if f.is_file():
                h.update(f.name.encode()); h.update(f.read_bytes())
        return h.hexdigest()[:10]

    version = _asset_version()
    index_html = _re.sub(r'((?:href|src)=")(/static/[^"?#]+)"', lambda m: f'{m.group(1)}{m.group(2)}?v={version}"',
                         (STATIC / "index.html").read_text(encoding="utf-8"))
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0  # static files: always revalidate (cheap 304s)

    @app.after_request
    def _static_cache(resp):
        # versioned asset URLs never change content, so the browser may keep them; everything else revalidates
        if request.path.startswith("/static/") and request.args.get("v") == version and resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp

    @app.get("/")
    def index():
        # never cached: after an update the browser must load the new app.js / app.css right away
        return Response(index_html, mimetype="text/html", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

    @app.get("/api/version")
    def app_version():
        return jsonify({"version": version})

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(STATIC, "favicon.ico")

    @app.get("/manifest.webmanifest")
    def manifest():
        name = config.APP_NAME
        return jsonify({"id": "/", "name": name, "short_name": name, "start_url": "/#/library", "scope": "/",
                        "description": "Your e-book library: KOReader sync, lubimyczytac metadata, Shelfmark downloads",
                        "display": "standalone", "display_override": ["standalone", "minimal-ui"],
                        "orientation": "any", "lang": "pl", "background_color": "#fbf8f1", "theme_color": "#1c2b3f",
                        "icons": [{"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                                  {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                                  {"src": "/static/icon-maskable-192.png", "sizes": "192x192", "type": "image/png", "purpose": "maskable"},
                                  {"src": "/static/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}],
                        "shortcuts": [{"name": "Czytaj dalej", "url": "/#/library", "icons": [{"src": "/static/icon-192.png", "sizes": "192x192"}]},
                                      {"name": "Statystyki", "url": "/#/stats", "icons": [{"src": "/static/icon-192.png", "sizes": "192x192"}]}]})

    @app.get("/sw.js")
    def service_worker():
        # the app's service worker, from the root so it covers the whole site
        body = (STATIC / "sw.js").read_text(encoding="utf-8").replace("__VERSION__", version)
        return Response(body, mimetype="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    if start_background:
        library.start_watcher()
        annas.start_worker()
        authors.start_auto()
        reading.start_backfill()
    return app
