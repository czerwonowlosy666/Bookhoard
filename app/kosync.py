"""A KOReader progress-sync server (the protocol of koreader-sync-server), at /kosync.

In KOReader: Tools → Progress sync → Custom sync server: http://<bookhoard>/kosync, then log in
with your Bookhoard user name and password. KOReader sends the md5 of the password as x-auth-key.
Positions are stored per document (KOReader's partial MD5 of the file) so several devices stay in
step; when the document is a book in the library, its progress also shows in Bookhoard.
"""
from __future__ import annotations

import time

from flask import Blueprint, jsonify, request

from . import db, reading, users

bp = Blueprint("kosync", __name__, url_prefix="/kosync")


def _user():
    name = request.headers.get("x-auth-user", "")
    ip = request.remote_addr or "?"
    if users.locked_out(ip, name):
        return None
    u = users.check_kosync(name, request.headers.get("x-auth-key", ""))
    users.note_attempt(ip, name, ok=bool(u))
    return u


def _unauthorized():
    return jsonify({"code": 2001, "message": "Unauthorized"}), 401


@bp.get("/healthcheck")
def healthcheck():
    return jsonify({"state": "OK"})


@bp.post("/users/create")
def create():
    # accounts are made in Bookhoard (Settings → Users); KOReader should use "Login"
    d = request.get_json(silent=True) or {}
    if users.check_kosync(d.get("username", ""), d.get("password", "")):
        return jsonify({"username": d.get("username")}), 201
    return jsonify({"code": 2005, "message": "Create the account in Bookhoard (Settings → Users), then log in."}), 402


@bp.get("/users/auth")
def auth():
    if not _user():
        return _unauthorized()
    return jsonify({"authorized": "OK"})


@bp.put("/syncs/progress")
def put_progress():
    u = _user()
    if not u:
        return _unauthorized()
    d = request.get_json(silent=True) or {}
    doc = (d.get("document") or "").strip().lower()
    if not doc:
        return jsonify({"code": 2003, "message": "Invalid request"}), 403
    now = int(time.time())
    try:
        pct = float(d.get("percentage") or 0)
    except (TypeError, ValueError):
        pct = 0.0
    db.execute("INSERT OR REPLACE INTO kosync_progress (user_id, document, progress, percentage, device, device_id, timestamp) "
               "VALUES (?, ?, ?, ?, ?, ?, ?)",
               (u["id"], doc, str(d.get("progress") or ""), pct, d.get("device"), d.get("device_id"), now))
    book_id = reading.book_for_document(doc)
    if book_id:
        reading.update(u["id"], book_id, pct, source="koreader", device=d.get("device"), at=now)
    return jsonify({"document": doc, "timestamp": now})


@bp.get("/syncs/progress/<document>")
def get_progress(document: str):
    u = _user()
    if not u:
        return _unauthorized()
    rows = db.query("SELECT document, progress, percentage, device, device_id, timestamp FROM kosync_progress "
                    "WHERE user_id = ? AND document = ?", (u["id"], document.lower()))
    if not rows:
        return jsonify({})
    return jsonify(dict(rows[0]))
