"""A tiny stand-in for Shelfmark's API (same routes and JSON shapes), used by the tests."""
import threading
import time

from flask import Flask, Response, jsonify, request, session

KEY = "test-key"
state_big = [False]  # demo: serve visible thumbnails
USER, PASSWORD = "admin", "hasło-123"
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4"
       b"\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")


def release(md5, title, author, fmt="epub", lang="pl"):
    return {"source": "direct_download", "source_id": md5, "title": title, "format": fmt,
            "language": lang, "size": "1.2MB", "size_bytes": 1200000, "download_url": None,
            "info_url": f"https://example.org/md5/{md5}", "protocol": "http", "indexer": "Direct Download",
            "seeders": None, "peers": None, "content_type": "ebook",
            "extra": {"author": author, "publisher": "Wydawnictwo", "year": "2015", "language": lang,
                      "preview": f"/api/covers/{md5}?url=aGVsbG8=" + ("&big=1" if state_big[0] else ""), "direct_download_provider": "annas_archive"}}


def make_app(state: dict) -> Flask:
    app = Flask("fake_shelfmark")
    app.secret_key = "x"
    state.setdefault("queue", {})
    state.setdefault("posted", [])

    @app.before_request
    def auth():
        if request.path in ("/api/health", "/api/auth/login"):
            return None
        if session.get("user") and state.get("sessions_valid", True):
            return None
        if request.headers.get("Authorization") != f"Bearer {KEY}" and request.headers.get("X-Api-Key") != KEY:
            return jsonify({"error": "Unauthorized"}), 401
        return None

    @app.post("/api/auth/login")
    def login():
        d = request.get_json() or {}
        state["logins"] = state.get("logins", 0) + 1
        if d.get("username") != USER or d.get("password") != PASSWORD:
            return jsonify({"error": "Invalid username or password."}), 401
        session["user"] = USER
        state["sessions_valid"] = True
        return jsonify({"success": True})

    @app.get("/api/release-sources")
    def sources():
        return jsonify([
            {"name": "direct_download", "display_name": "Direct Download", "enabled": True,
             "supported_content_types": ["ebook"], "browse_results_are_releases": True},
            {"name": "libgen", "display_name": "LibGen", "enabled": True,
             "supported_content_types": ["ebook"], "browse_results_are_releases": True},
            {"name": "prowlarr", "display_name": "Prowlarr", "enabled": False,
             "supported_content_types": ["ebook", "audiobook"], "browse_results_are_releases": False},
        ])

    @app.get("/api/releases")
    def releases():
        state["last_search"] = request.args.to_dict(flat=False)
        q = (request.args.get("query") or request.args.get("title") or request.args.get("author") or "").lower()
        if request.args.get("author") and "prus" not in request.args.get("author", "").lower():
            q = "nothing"
        if q == "fail":
            return jsonify({"error": "Anna's Archive is not reachable"}), 503
        items = [
            release("d4c8726256b3cacbbe91a65c60d10cfc", "Lalka", "Bolesław Prus"),
            release("0123456789abcdef0123456789abcdef", "Lalka. Tom 2", "Bolesław Prus"),
        ]
        items = [r for r in items if q.split()[0] in r["title"].lower()] if q else []
        return jsonify({"releases": items, "book": {}, "sources_searched": [request.args.get("source")],
                        "column_config": None, "search_info": {request.args.get("source"): {"total_results": 57}}})

    @app.post("/api/releases/download")
    def download():
        data = request.get_json()
        if "source" not in data or "source_id" not in data:
            return jsonify({"error": "source is required"}), 400
        state["posted"].append(data)
        tid = data["source_id"]
        state["queue"][tid] = {"id": tid, "title": data["title"], "author": data.get("author"),
                               "format": data.get("format"), "size": data.get("size"),
                               "preview": data.get("preview"), "content_type": "ebook",
                               "progress": 40.0, "status": "downloading", "status_message": "Downloading",
                               "retry_available": False, "added_time": time.time(), "finished_at": None}
        return jsonify({"status": "queued", "priority": 0})

    @app.get("/api/status")
    def status():
        groups: dict = {}
        for t in state["queue"].values():
            groups.setdefault(t["status"], {})[t["id"]] = t
        return jsonify(groups)

    @app.post("/api/download/<path:tid>/retry")
    def retry(tid):
        state["queue"][tid].update(status="queued", retry_available=False)
        return jsonify({"status": "queued"})

    @app.delete("/api/download/<path:tid>/cancel")
    def cancel(tid):
        state["queue"][tid].update(status="cancelled")
        return jsonify({"status": "cancelled"})

    @app.get("/api/covers/<cid>")
    def cover(cid):
        if request.args.get("big"):
            import io
            from PIL import Image
            buf = io.BytesIO()
            Image.new("RGB", (200, 300), (40 + hash(cid) % 180, 90, 140)).save(buf, "PNG")
            return Response(buf.getvalue(), mimetype="image/png")
        return Response(PNG, mimetype="image/png")

    return app


def serve(state: dict, port: int = 0):
    """Start in a thread; returns the base URL."""
    from werkzeug.serving import make_server
    srv = make_server("127.0.0.1", port, make_app(state), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}", srv
