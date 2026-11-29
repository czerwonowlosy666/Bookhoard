"""Recreate a running container from a freshly built image, keeping all of its settings.

`docker restart` keeps using the image the container was created from, so after
`docker build -t bookhoard:latest` the old code would keep running. This does what Unraid's
"Edit → Apply" does, from the command line:

    docker run --rm --entrypoint python -v /var/run/docker.sock:/var/run/docker.sock \\
        bookhoard:latest -m app.updater bookhoard bookhoard:latest

Settings that came from the old *image* (its PATH, default command, labels…) are dropped so the
new image's defaults apply; everything set on the container (template variables, ports, volumes,
network, IP, labels Unraid uses) is kept. Talks to the Docker API over the socket with the
standard library only.
"""
from __future__ import annotations

import http.client
import json
import socket
import sys
import time
import urllib.parse

SOCK = "/var/run/docker.sock"


class _Conn(http.client.HTTPConnection):
    def __init__(self):
        super().__init__("localhost", timeout=120)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(120)
        self.sock.connect(SOCK)


def api(method: str, path: str, body=None, ok=(200, 201, 204, 304)):
    c = _Conn()
    data = json.dumps(body).encode() if body is not None else None
    c.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
    r = c.getresponse()
    raw = r.read()
    if r.status not in ok:
        raise SystemExit(f"Docker API {method} {path} → {r.status}: {raw.decode(errors='replace')[:400]}")
    return json.loads(raw) if raw and raw[:1] in b"[{" else None


def q(s: str) -> str:
    return urllib.parse.quote(s, safe="")


def _minus_image(value, image_value):
    """Keep a container setting only if it differs from what the old image provided."""
    return None if value == image_value else value


def build_create_body(old: dict, old_image: dict, new_image_ref: str) -> tuple[dict, dict]:
    cfg = dict(old["Config"])
    icfg = (old_image or {}).get("Config") or {}
    image_env = set(icfg.get("Env") or [])
    image_labels = icfg.get("Labels") or {}

    body = {k: v for k, v in cfg.items() if k not in ("Hostname", "Image", "Volumes", "Env", "Labels",
                                                      "Cmd", "Entrypoint", "Healthcheck", "WorkingDir", "User")}
    if cfg.get("Hostname") and not old["Id"].startswith(cfg["Hostname"]):
        body["Hostname"] = cfg["Hostname"]  # a hostname someone chose, not the default (the old id)
    body["Image"] = new_image_ref
    body["Env"] = [e for e in (cfg.get("Env") or []) if e not in image_env]
    body["Labels"] = {k: v for k, v in (cfg.get("Labels") or {}).items() if image_labels.get(k) != v}
    for key in ("Cmd", "Entrypoint", "Healthcheck", "WorkingDir", "User"):
        v = _minus_image(cfg.get(key), icfg.get(key))
        if v not in (None, "", []):
            body[key] = v
    body["HostConfig"] = old["HostConfig"]

    nets = (old.get("NetworkSettings") or {}).get("Networks") or {}
    mode = old["HostConfig"].get("NetworkMode") or "default"
    endpoints = {}
    for name, n in nets.items():
        ep = {}
        if n.get("IPAMConfig"):
            ep["IPAMConfig"] = n["IPAMConfig"]
        aliases = [a for a in (n.get("Aliases") or []) if not old["Id"].startswith(a)]
        if aliases:
            ep["Aliases"] = aliases
        if n.get("MacAddress") and name not in ("bridge", "host"):
            ep["MacAddress"] = n["MacAddress"]
        endpoints[name] = ep
    first = mode if mode in endpoints else next(iter(endpoints), None)
    if first and first not in ("host", "none") and not mode.startswith("container:"):
        body["NetworkingConfig"] = {"EndpointsConfig": {first: endpoints[first]}}
    extra = {k: v for k, v in endpoints.items() if k != first and k not in ("host", "none")}
    return body, extra


def main(name: str, image_ref: str) -> None:
    old = api("GET", f"/containers/{q(name)}/json")
    new_img = api("GET", f"/images/{q(image_ref)}/json")
    if old["Image"] == new_img["Id"]:
        print(f"{name} already runs the newest {image_ref} – restarting it.")
        api("POST", f"/containers/{q(name)}/restart")
        return
    if old["Config"].get("Image") != image_ref:
        print(f"Note: {name} was created from '{old['Config'].get('Image')}'. It will now run '{image_ref}'. "
              f"In Unraid, set the template's Repository to '{image_ref}' too, or the next Edit → Apply goes back.")
    old_image = api("GET", f"/images/{q(old['Image'])}/json", ok=(200, 404)) or {}
    body, extra = build_create_body(old, old_image, image_ref)
    was_running = old["State"].get("Running")

    backup = f"{name}-old-{int(time.time())}"
    if was_running:
        print(f"Stopping {name}…")
        api("POST", f"/containers/{q(name)}/stop?t=30")
    api("POST", f"/containers/{q(name)}/rename?name={q(backup)}")
    try:
        created = api("POST", f"/containers/create?name={q(name)}", body)
        for net, ep in extra.items():
            api("POST", f"/networks/{q(net)}/connect", {"Container": created["Id"], "EndpointConfig": ep})
        if was_running:
            api("POST", f"/containers/{created['Id']}/start")
    except BaseException:
        print("Creating the new container failed – putting the old one back.")
        try:
            api("DELETE", f"/containers/{q(name)}?force=1", ok=(200, 204, 404))
        finally:
            api("POST", f"/containers/{q(backup)}/rename?name={q(name)}")
            if was_running:
                api("POST", f"/containers/{q(name)}/start")
        raise
    api("DELETE", f"/containers/{q(backup)}")
    print(f"{name} now runs the new {image_ref}.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: python -m app.updater <container-name> [image]")
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "bookhoard:latest")
