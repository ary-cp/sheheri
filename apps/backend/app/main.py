import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi import _rate_limit_exceeded_handler
from sqlalchemy.exc import DataError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.middleware.sessions import SessionMiddleware

from .config import get_settings
from .database import SessionLocal, init_db, overloaded, refuse_unstorable_input
from .http_guards import BodySizeLimit, SecurityHeaders, database_unavailable, install_log_redaction
from .rate_limit import limiter
from .routers.admin import router as admin_router
from .routers.business import router as business_router
from .routers.auth import router as auth_router
from .routers.media import router as media_router
from .routers.legal import router as legal_router
from .routers.messages import router as messages_router
from .routers.notifications import router as notifications_router
from .routers.polls import router as polls_router
from .routers.posts import router as posts_router
from .routers.places import router as places_router
from .routers.moderation import router as moderation_router
from .routers.sos import router as sos_router
from .routers.trending import router as trending_router
from .routers.users import router as users_router
from .seed import seed_demo_if_needed
from .housekeeping import run_housekeeping
from .services.moderation import run_sweep


settings = get_settings()
log = logging.getLogger("sheheri.moderation")


async def moderation_sweeper(interval_seconds: int) -> None:
    """The time-based steps of the penalty ladder (a cooldown ending, enough
    views arriving) have no request to trigger them, so they need a clock.
    Safe with several API processes: each step is claimed once in the ledger."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            result = await run_in_threadpool(run_sweep)
            if result["applied"] or result["failed"]:
                log.info("Automatic moderation sweep: %s applied, %s failed", len(result["applied"]), result["failed"])
        except Exception:
            log.exception("Automatic moderation sweep failed")
        # Erasing what has run out: receipts, deleted accounts' sealed records,
        # retention periods and photos (app/housekeeping.py, also run by the
        # standalone moderation worker). Each step logs its own failure.
        await run_in_threadpool(run_housekeeping)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.https_frontend and not (settings.cloudinary_cloud_name and settings.cloudinary_api_key):
        # Most hosts give a web process a disk that is wiped on every deploy:
        # photos stored in uploads/ would vanish, their posts left with broken links.
        logging.getLogger("sheheri").warning(
            "Cloudinary is not configured: uploaded photos are kept in uploads/ on this server's disk. "
            "On a host whose disk is reset on deploy they will be lost. Set CLOUDINARY_* or mount a persistent disk.")
    if settings.https_frontend:
        try:
            import PIL
            if tuple(int(part) for part in PIL.__version__.split(".")[:2]) < (13, 0):
                # Pillow 13 needs Python 3.11 or later (requirements.txt picks it there).
                logging.getLogger("sheheri").warning(
                    "Pillow %s has 24 known vulnerabilities fixed in 13.0.0, which needs Python 3.11 or later. "
                    "Uploads are guarded (four decoders only, comment-stuffed GIFs refused), but move to Python 3.11+.", PIL.__version__)
        except (ImportError, ValueError):
            pass
    if settings.https_frontend and settings.legal_details_missing:
        # The privacy notice and the grievance page show "to be filled in" until
        # these are set; the IT Rules ask for the grievance officer's details.
        logging.getLogger("sheheri").warning("Legal details missing for the privacy and grievance pages: %s",
                                             ", ".join(settings.legal_details_missing))
    init_db()
    if settings.seed_demo:
        seed_demo_if_needed()
    sweeper = None
    # Also with enforcement off: the sweep is what ends a timed shadowban.
    if settings.moderation_sweep_minutes > 0:
        sweeper = asyncio.create_task(moderation_sweeper(settings.moderation_sweep_minutes * 60))
    try:
        yield
    finally:
        if sweeper:
            sweeper.cancel()
            with suppress(asyncio.CancelledError):
                await sweeper


# The interactive documentation lists every route and parameter: handy on a
# laptop, a map for anyone probing production (API_DOCS, off for https).
_docs = settings.docs_enabled
app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan,
              docs_url="/docs" if _docs else None, redoc_url="/redoc" if _docs else None,
              openapi_url="/openapi.json" if _docs else None)
install_log_redaction()

# Task 3 — slowapi: per-IP rate limiting. The decorator on each endpoint reads
# this limiter off `request.app.state.limiter`. Exceeding a limit raises
# RateLimitExceeded which we map to a 429 with a friendly JSON body.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_exception_handler(DataError, refuse_unstorable_input)
app.add_exception_handler(PoolTimeout, overloaded)
# PostgreSQL unreachable, restarting, or a statement over DB_STATEMENT_TIMEOUT_MS.
app.add_exception_handler(OperationalError, database_unavailable)
app.add_exception_handler(InterfaceError, database_unavailable)
app.add_middleware(SlowAPIMiddleware)
# Inside CORS, so a refused body still carries the CORS headers the browser needs to read it.
app.add_middleware(BodySizeLimit)

def cors_origins_for(config) -> list[str]:
    """CORS: Next.js runs on :3000 (both `localhost` and `127.0.0.1` are treated
    as different origins by the browser, so we whitelist both for local dev).
    Only for local development: an https deployment trusts exactly
    CORS_ORIGINS, so a page running on a visitor's own localhost:3000 cannot
    call it with their cookie."""
    origins = list(config.allowed_origins)
    if not config.https_frontend:
        for dev_origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
            if dev_origin not in origins:
                origins.append(dev_origin)
    return origins


_cors_origins = cors_origins_for(settings)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    same_site="lax",
    https_only=settings.secure_cookies,
)
app.add_middleware(SecurityHeaders, hsts=settings.secure_cookies, docs_paths=("/docs", "/redoc") if _docs else ())

app.include_router(users_router)
app.include_router(posts_router)
app.include_router(places_router)
app.include_router(moderation_router)
app.include_router(sos_router)
app.include_router(auth_router)
app.include_router(notifications_router)
app.include_router(trending_router)
app.include_router(polls_router)
app.include_router(messages_router)
app.include_router(admin_router)
app.include_router(business_router)
app.include_router(media_router)
app.include_router(legal_router)


class UploadedFiles(StaticFiles):
    """Uploaded images, served so that a browser treats them as images only:
    never sniffed into another type, never run as a page. Names are random,
    so a file never changes and can be cached for good."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


# Static mount for user-uploaded images. Created on first upload by the
# media router if it doesn't exist, but we ensure it exists at boot too.
_UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads"
_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", UploadedFiles(directory=str(_UPLOAD_DIR)), name="uploads")
