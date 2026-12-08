"""
Sheheri · rate limiting (Task 3)

Wraps slowapi's Limiter. Write endpoints decorate with @limiter.limit("N/minute")
and take a `request: Request` parameter (slowapi reads the key func off it).

Keys: a request with a valid session cookie counts against its account, any
other request against its IP address. Counting signed-in people by address put
everyone behind one network address (a campus, an office, a mobile carrier's
NAT) into a single bucket: on a shared address ten posts a minute was the limit
for all of them together. Routes used before there is an account (anonymous
sign-up, OAuth) count per address explicitly, with `key_func=ip_key`.

Counters: RATE_LIMIT_STORAGE_URI. With the default memory:// they live in
each API process, so with several processes (uvicorn --workers N, or several
servers) a limit is per process: N times higher for anyone who opens new
connections. A redis:// URI shares them; when Redis cannot be reached the
limiter falls back to per-process memory rather than failing the request.

The address: with TRUSTED_PROXY_HOPS=0 (the default) the connection's own
address. Behind proxies that append to X-Forwarded-For, the entry that many
places from the right: the address the outermost trusted proxy saw. Entries to
the left of it are written by the client and are never used.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address


def client_address(request) -> str:
    from .config import get_settings
    hops = get_settings().trusted_proxy_hops
    if hops > 0:
        forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
        if len(forwarded) >= hops:
            return forwarded[-hops]
        if forwarded:
            return forwarded[0]
    return get_remote_address(request)


def ip_key(request) -> str:
    return "ip:" + client_address(request)


def client_key(request) -> str:
    """Per account when the request carries a valid session, per address otherwise."""
    from .dependencies import SESSION_COOKIE, token_claims   # here: dependencies imports the app's modules
    claims = token_claims(request.cookies.get(SESSION_COOKIE))
    if claims:
        return "user:" + str(claims["sub"])
    return ip_key(request)


def _storage_uri() -> str:
    from .config import get_settings
    return get_settings().rate_limit_storage_uri


_STORAGE = _storage_uri()
limiter = Limiter(key_func=client_key, storage_uri=_STORAGE,
                  in_memory_fallback_enabled=not _STORAGE.startswith("memory://"))
