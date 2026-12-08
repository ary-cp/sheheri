"""
Sheheri · Media upload router

Accepts multipart image uploads from authenticated viewers and writes them to
the local `uploads/` directory. Returns a relative URL like "/uploads/<id>.jpg"
that the frontend concatenates with the backend origin.

Security (Tasks 1, 2, 3):
  * Auth: viewer cookie (Depends(get_current_user)) — no spoofable header.
  * Rate limit: 5/min per account.
  * MIME allowlist: jpeg/png/webp/gif. Returns 415 on bad type.
  * Size: 8 MB hard ceiling. Returns 413 on overflow.
  * Real MIME via python-magic (sniffs the bytes) — header alone is not trusted.
  * Every image is decoded and re-encoded from its pixels (services/images.py):
    no EXIF GPS position, phone model or other metadata is stored, the long
    edge is at most 2048 px, and a file that is also a script stops being one.
  * UUID-only filenames + path-traversal guard.

NOTE: We intentionally do NOT use `from __future__ import annotations` here.
FastAPI's dependency analyzer resolves parameter type hints at route-
registration time; with PEP 563 active, `UploadFile` becomes a ForwardRef
that `create_model_field` can't evaluate, and the worker crashes on import.
Keeping runtime annotations here is the supported pattern for file uploads.
"""

import logging
import os
import uuid
from pathlib import Path
from typing import Final

import anyio
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from ..config import get_settings
from ..database import ReleaseSessionRoute, private_limiter
from ..dependencies import get_current_user
from ..models import User
from ..rate_limit import limiter
from ..services.images import ImageRejected, ImageToolMissing, clean_image
from ..services.media_service import media_service


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/media", tags=["media"], route_class=ReleaseSessionRoute)

# ── config ─────────────────────────────────────────────────────────────────

MAX_UPLOAD_BYTES: Final[int] = 8 * 1024 * 1024  # 8 MB hard ceiling

ALLOWED_MIME: Final[dict[str, str]] = {
    "image/jpeg": "jpg",
    "image/jpg":  "jpg",
    "image/png":  "png",
    "image/webp": "webp",
    "image/gif":  "gif",
}

# Uploads directory lives next to the backend app — mounted at /uploads in main.
UPLOAD_DIR: Final[Path] = Path(__file__).resolve().parent.parent.parent / "uploads"


def _ensure_upload_dir() -> Path:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return UPLOAD_DIR


def _sniff_mime(payload: bytes) -> str | None:
    """
    Real MIME detection from bytes. We import lazily so the backend still boots
    if libmagic isn't available on the host (uploads will then fall back to the
    declared content-type — logged as a warning).
    """
    try:
        import magic  # python-magic
    except ImportError:
        logger.warning("python-magic not available; falling back to declared content-type.")
        return None
    try:
        return magic.from_buffer(payload, mime=True)
    except Exception as exc:  # libmagic unhappy
        logger.warning("magic.from_buffer failed: %s", exc)
        return None


# ── endpoint ───────────────────────────────────────────────────────────────


@router.post("/upload", response_model=None)
@limiter.limit("5/minute")
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    viewer: User = Depends(get_current_user),
):
    """
    Accepts one image. Validates mime + size, writes it as <uuid>.<ext>, and
    returns `{ "url": "/uploads/<filename>" }`.
    """

    declared = (file.content_type or "").lower()
    if declared not in ALLOWED_MIME:
        raise HTTPException(
            status_code=415,
            detail="Only JPEG, PNG, WEBP, and GIF images are allowed.",
        )

    # Read at most one byte past the ceiling: reading the whole upload first
    # meant a 1 GB request was held in memory before it was refused.
    payload = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(payload) == 0:
        raise HTTPException(status_code=400, detail="Empty upload.")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 8 MB limit.")

    # Sniff real MIME from bytes; fall back to declared if libmagic missing.
    sniffed = _sniff_mime(payload)
    effective = sniffed or declared
    if effective not in ALLOWED_MIME:
        raise HTTPException(
            status_code=415,
            detail=f"File contents do not match an allowed image type (detected: {effective}).",
        )

    # Decoding and encoding take a moment of CPU: on two threads of their own,
    # so a burst of uploads cannot hold up every other request.
    try:
        payload, _mime, ext = await anyio.to_thread.run_sync(clean_image, payload, limiter=private_limiter("images", 2))
    except ImageRejected as error:
        raise HTTPException(status_code=415, detail=str(error))
    except ImageToolMissing as error:
        logger.error("%s", error)
        raise HTTPException(status_code=503, detail="Photo uploads are unavailable right now.")
    filename = f"{uuid.uuid4().hex}.{ext}"

    # Try Cloudinary Upload if configured
    settings = get_settings()
    if all([settings.cloudinary_cloud_name, settings.cloudinary_api_key]):
        cloud_url = await media_service.upload_file(payload, filename)
        if cloud_url:
            return {"url": cloud_url, "uploaded_by": viewer.id, "storage": "cloudinary"}

    # Fallback to Local Storage
    target_path = _ensure_upload_dir() / filename
    resolved = target_path.resolve()
    if os.path.commonpath([str(resolved), str(UPLOAD_DIR.resolve())]) != str(
        UPLOAD_DIR.resolve()
    ):
        raise HTTPException(status_code=400, detail="Invalid upload path.")

    with open(resolved, "wb") as out:
        out.write(payload)

    return {"url": f"/uploads/{filename}", "uploaded_by": viewer.id, "storage": "local"}
