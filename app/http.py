"""Shared outbound HTTP session."""
import threading

import requests

from .config import config

_local = threading.local()


def session() -> requests.Session:
    s = getattr(_local, "s", None)
    if s is None:
        s = requests.Session()
        s.headers.update({
            "User-Agent": config.USER_AGENT,
            "Accept-Language": "pl,en;q=0.8",
        })
        if config.HTTP_PROXY:
            s.proxies = {"http": config.HTTP_PROXY, "https": config.HTTP_PROXY}
        _local.s = s
    return s


def get(url: str, **kw) -> requests.Response:
    kw.setdefault("timeout", 30)
    r = session().get(url, **kw)
    r.raise_for_status()
    return r


def describe_error(e: Exception, host: str) -> str:
    """Short, human explanation of a failed request."""
    import requests
    status = getattr(getattr(e, "response", None), "status_code", None)
    text = str(e)
    if status:
        return f"{host}: HTTP {status}"
    if isinstance(e, requests.exceptions.SSLError) or "SSL" in text:
        if "WRONG_VERSION_NUMBER" in text or "wrong version number" in text:
            return (f"{host}: secure connection failed – something that isn't {host} answered "
                    "(usually the domain is blocked by your internet provider's DNS; try --dns 1.1.1.1)")
        return f"{host}: secure connection failed ({type(e).__name__})"
    if isinstance(e, requests.exceptions.ConnectionError):
        if "Name or service not known" in text or "NameResolutionError" in text or "getaddrinfo" in text:
            return f"{host}: domain not found (DNS) – the mirror may be gone or blocked"
        return f"{host}: can't connect (blocked or offline)"
    if isinstance(e, requests.exceptions.Timeout):
        return f"{host}: timed out"
    return f"{host}: {type(e).__name__}"
