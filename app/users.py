"""User accounts: login sessions, admin rights, and the KOReader sync key.

The first admin comes from APP_USER / APP_PASSWORD (as before), so existing setups keep working:
that pair is always accepted for that user, also by OPDS (Basic auth) and KOReader sync.
With no password anywhere (APP_PASSWORD empty and no user with a password) the first visit shows a
setup page that names the admin account and sets its password. OPEN_ACCESS=true skips all of that
(no login, everyone acts as the first admin – only behind your own auth proxy).

Failed logins are counted per IP address and user name: 10 failures in 15 minutes lock that pair
out for the rest of the 15 minutes (the web login, OPDS/Basic auth and KOReader sync).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time

from werkzeug.security import check_password_hash, generate_password_hash

from . import db
from .config import config

SESSION_DAYS = 90


def _table() -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE COLLATE NOCASE,
        password_hash TEXT,
        kosync_key TEXT,           -- md5(password): what KOReader's sync plugin sends
        is_admin INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at REAL NOT NULL, last_seen REAL NOT NULL)""")


def init() -> None:
    """Create the first admin from APP_USER and give orphaned shelves to them."""
    _table()
    if not db.query("SELECT 1 FROM users LIMIT 1"):
        db.execute("INSERT INTO users (username, is_admin, created_at) VALUES (?, 1, ?)",
                   (config.APP_USER or "admin", time.time()))
    if config.APP_PASSWORD:
        u = by_name(config.APP_USER)
        if u is None:
            db.execute("INSERT INTO users (username, is_admin, created_at) VALUES (?, 1, ?)", (config.APP_USER, time.time()))
            u = by_name(config.APP_USER)
        if not u["password_hash"]:
            set_password(u["id"], config.APP_PASSWORD)
    first = first_admin()
    db.execute("UPDATE shelves SET user_id = ? WHERE user_id IS NULL", (first["id"],))


def public(u: dict | None) -> dict | None:
    if not u:
        return None
    return {"id": u["id"], "username": u["username"], "is_admin": bool(u["is_admin"]),
            "has_password": bool(u.get("password_hash"))}


def by_name(name: str) -> dict | None:
    rows = db.query("SELECT * FROM users WHERE username = ? COLLATE NOCASE", ((name or "").strip(),))
    return dict(rows[0]) if rows else None


def by_id(uid: int) -> dict | None:
    rows = db.query("SELECT * FROM users WHERE id = ?", (uid,))
    return dict(rows[0]) if rows else None


def first_admin() -> dict:
    rows = db.query("SELECT * FROM users WHERE is_admin = 1 ORDER BY id LIMIT 1") or db.query("SELECT * FROM users ORDER BY id LIMIT 1")
    return dict(rows[0])


def listing() -> list[dict]:
    return [public(dict(r)) for r in db.query("SELECT * FROM users ORDER BY username COLLATE NOCASE")]


def auth_required() -> bool:
    return bool(config.APP_PASSWORD) or bool(db.query("SELECT 1 FROM users WHERE password_hash IS NOT NULL LIMIT 1"))


def needs_setup() -> bool:
    return not config.OPEN_ACCESS and not auth_required()


def setup_admin(username: str, password: str) -> dict:
    """First run: the first admin gets a name and a password."""
    username = (username or "").strip()
    if not username or len(username) > 60 or any(c in username for c in ":/\\"):
        raise ValueError("Pick a user name (no : / \\).")
    if len(password or "") < 8:
        raise ValueError("The password needs at least 8 characters.")
    first = first_admin()
    other = by_name(username)
    if other and other["id"] != first["id"]:
        raise ValueError("That user name is taken.")
    db.execute("UPDATE users SET username = ?, is_admin = 1 WHERE id = ?", (username, first["id"]))
    set_password(first["id"], password)
    return by_id(first["id"])


# ------------------------------------------------------------------ failed-login limit

MAX_FAILS = 10
WINDOW = 15 * 60
_fails: dict[tuple[str, str], list[float]] = {}
_fails_lock = threading.Lock()


def _key(ip: str, username: str) -> tuple[str, str]:
    return (ip or "?", (username or "").strip().lower())


def locked_out(ip: str, username: str) -> bool:
    now = time.time()
    with _fails_lock:
        times = [t for t in _fails.get(_key(ip, username), []) if now - t < WINDOW]
        if times:
            _fails[_key(ip, username)] = times
        else:
            _fails.pop(_key(ip, username), None)
        return len(times) >= MAX_FAILS


def note_attempt(ip: str, username: str, ok: bool) -> None:
    with _fails_lock:
        if ok:
            _fails.pop(_key(ip, username), None)
            return
        if len(_fails) > 10000:  # someone spraying names: forget the oldest
            for k in sorted(_fails, key=lambda k: _fails[k][-1])[:5000]:
                _fails.pop(k, None)
        _fails.setdefault(_key(ip, username), []).append(time.time())


def set_password(uid: int, password: str) -> None:
    if len(password or "") < 4:
        raise ValueError("The password needs at least 4 characters.")
    db.execute("UPDATE users SET password_hash = ?, kosync_key = ? WHERE id = ?",
               (generate_password_hash(password), hashlib.md5(password.encode()).hexdigest(), uid))


def create(username: str, password: str, is_admin: bool = False) -> dict:
    username = (username or "").strip()
    if not username or len(username) > 60 or any(c in username for c in ":/\\"):
        raise ValueError("Pick a user name (no : / \\).")
    if by_name(username):
        raise ValueError("That user name is taken.")
    db.execute("INSERT INTO users (username, is_admin, created_at) VALUES (?, ?, ?)", (username, 1 if is_admin else 0, time.time()))
    u = by_name(username)
    set_password(u["id"], password)
    return public(by_id(u["id"]))


def update(uid: int, is_admin: bool | None = None, password: str | None = None) -> dict:
    u = by_id(uid)
    if not u:
        raise ValueError("No such user.")
    if is_admin is not None:
        if not is_admin and u["is_admin"] and db.query("SELECT COUNT(*) FROM users WHERE is_admin = 1")[0][0] <= 1:
            raise ValueError("There must be at least one admin.")
        db.execute("UPDATE users SET is_admin = ? WHERE id = ?", (1 if is_admin else 0, uid))
    if password:
        set_password(uid, password)
        db.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))  # log out everywhere else
    return public(by_id(uid))


def delete(uid: int) -> None:
    u = by_id(uid)
    if not u:
        return
    if u["is_admin"] and db.query("SELECT COUNT(*) FROM users WHERE is_admin = 1")[0][0] <= 1:
        raise ValueError("There must be at least one admin.")
    db.execute("DELETE FROM shelves WHERE user_id = ?", (uid,))
    for t in ("reading", "reading_events", "kosync_progress", "user_books"):
        db.execute(f"DELETE FROM {t} WHERE user_id = ?", (uid,))
    db.execute("DELETE FROM users WHERE id = ?", (uid,))


def check(username: str, password: str) -> dict | None:
    u = by_name(username)
    if not u or not password:
        return None
    if config.APP_PASSWORD and hmac.compare_digest(u["username"].lower(), (config.APP_USER or "").lower()) \
            and hmac.compare_digest(password, config.APP_PASSWORD):
        return u
    if u.get("password_hash") and check_password_hash(u["password_hash"], password):
        return u
    return None


def check_kosync(username: str, key: str) -> dict | None:
    """KOReader sends md5(password) as x-auth-key."""
    u = by_name(username)
    if not u or not key:
        return None
    keys = [u.get("kosync_key")]
    if config.APP_PASSWORD and u["username"].lower() == (config.APP_USER or "").lower():
        keys.append(hashlib.md5(config.APP_PASSWORD.encode()).hexdigest())
    return u if any(k and hmac.compare_digest(k, key.lower()) for k in keys) else None


def new_session(uid: int) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    db.execute("INSERT INTO sessions (token, user_id, created_at, last_seen) VALUES (?, ?, ?, ?)", (token, uid, now, now))
    db.execute("DELETE FROM sessions WHERE last_seen < ?", (now - SESSION_DAYS * 86400,))
    return token


def from_session(token: str | None) -> dict | None:
    if not token:
        return None
    rows = db.query("SELECT u.*, s.last_seen FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?", (token,))
    if not rows:
        return None
    u = dict(rows[0])
    if time.time() - u["last_seen"] > SESSION_DAYS * 86400:
        return None
    if time.time() - u["last_seen"] > 3600:
        db.execute("UPDATE sessions SET last_seen = ? WHERE token = ?", (time.time(), token))
    return u


def end_session(token: str | None) -> None:
    if token:
        db.execute("DELETE FROM sessions WHERE token = ?", (token,))
