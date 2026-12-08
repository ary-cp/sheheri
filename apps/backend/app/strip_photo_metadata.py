"""Remove the location and camera details from photos stored before October 2026.

python -m app.strip_photo_metadata            read-only: how many stored photos carry them
python -m app.strip_photo_metadata --apply    rewrite those photos without them

Until the upload fix, a photo was stored exactly as the phone sent it, and a
phone photo can carry the GPS position where it was taken (often a home), the
phone's make and model and the time. New uploads are re-encoded without any of
it (services/images.py); this cleans the ones stored before.

The pixels are not touched: only metadata blocks are removed from JPEG, PNG and
WebP files. A JPEG keeps a minimal EXIF block with nothing but its orientation,
so a portrait photo does not turn sideways. GIFs carry no EXIF and are left.

- Local files (uploads/): rewritten in place.
- Cloudinary: every photo the database links to (posts, comments, profile
  pictures) is downloaded in its original form, cleaned, and uploaded again
  under the same public id with overwrite and CDN invalidation. Needs the
  CLOUDINARY_* settings. Cloudinary keeps the original file as uploaded; only
  transformed deliveries drop metadata, so the originals have to be replaced.

Run the read-only check first; take a backup of uploads/ before --apply.
"""
from __future__ import annotations

import argparse
import re
import struct
import sys
from pathlib import Path
from urllib.parse import urlsplit

UPLOADS = Path(__file__).resolve().parent.parent / "uploads"

# ── JPEG ───────────────────────────────────────────────────────────────────
# Segments that can carry metadata: APP1 (EXIF, XMP), APP13 (IPTC, Photoshop),
# APP12, COM (comments). APP0 (JFIF), APP2 (ICC colour profile) and APP14
# (Adobe colour transform) are needed to show the picture right and are kept.
_DROP_JPEG = {0xE1, 0xEC, 0xED, 0xFE}


def _jpeg_orientation(app1: bytes) -> int | None:
    """The EXIF Orientation (1-8) in an APP1 payload, if any."""
    if not app1.startswith(b"Exif\x00\x00"):
        return None
    tiff = app1[6:]
    if len(tiff) < 8:
        return None
    order = "<" if tiff[:2] == b"II" else ">" if tiff[:2] == b"MM" else None
    if order is None:
        return None
    offset = struct.unpack(order + "I", tiff[4:8])[0]
    if offset + 2 > len(tiff):
        return None
    count = struct.unpack(order + "H", tiff[offset:offset + 2])[0]
    for i in range(count):
        entry = offset + 2 + 12 * i
        if entry + 12 > len(tiff):
            return None
        tag, kind = struct.unpack(order + "HH", tiff[entry:entry + 4])
        if tag == 0x0112 and kind == 3:
            value = struct.unpack(order + "H", tiff[entry + 8:entry + 10])[0]
            return value if 1 <= value <= 8 else None
    return None


def _only_orientation(app1: bytes) -> bool:
    """An EXIF block that holds nothing but the orientation (what this tool
    writes): already clean, so a second run leaves the file alone."""
    if not app1.startswith(b"Exif\x00\x00") or len(app1) < 6 + 8 + 2 + 12 + 4:
        return False
    tiff = app1[6:]
    order = "<" if tiff[:2] == b"II" else ">" if tiff[:2] == b"MM" else None
    if order is None:
        return False
    offset = struct.unpack(order + "I", tiff[4:8])[0]
    if offset + 2 + 12 + 4 > len(tiff):
        return False
    count = struct.unpack(order + "H", tiff[offset:offset + 2])[0]
    tag = struct.unpack(order + "H", tiff[offset + 2:offset + 4])[0]
    next_ifd = struct.unpack(order + "I", tiff[offset + 14:offset + 18])[0]
    return count == 1 and tag == 0x0112 and next_ifd == 0


def _orientation_only_app1(orientation: int) -> bytes:
    """An EXIF block holding one tag: Orientation."""
    tiff = b"MM\x00\x2a\x00\x00\x00\x08" + struct.pack(">H", 1) + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + struct.pack(">I", 0)
    payload = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def strip_jpeg(data: bytes) -> bytes | None:
    if not data.startswith(b"\xff\xd8"):
        return None
    out, i, removed, orientation = [b"\xff\xd8"], 2, False, None
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None                                  # not a marker where one must be: leave the file alone
        marker = data[i + 1]
        if marker == 0xFF:                               # fill byte
            i += 1
            continue
        if marker == 0xDA or marker == 0xD9:             # start of scan / end: the rest is image data
            break
        size = struct.unpack(">H", data[i + 2:i + 4])[0]
        segment = data[i:i + 2 + size]
        if marker == 0xE1 and _only_orientation(segment[4:]):
            out.append(segment)
        elif marker in _DROP_JPEG:
            removed = True
            if marker == 0xE1 and orientation is None:
                orientation = _jpeg_orientation(segment[4:])
        else:
            out.append(segment)
        i += 2 + size
    if not removed:
        return None
    if orientation and orientation != 1:
        out.insert(1, _orientation_only_app1(orientation))
    out.append(data[i:])
    return b"".join(out)


# ── PNG ────────────────────────────────────────────────────────────────────
_DROP_PNG = {b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"}


def strip_png(data: bytes) -> bytes | None:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    out, i, removed = [data[:8]], 8, False
    while i + 12 <= len(data):
        length = struct.unpack(">I", data[i:i + 4])[0]
        kind = data[i + 4:i + 8]
        chunk = data[i:i + 12 + length]
        if kind in _DROP_PNG:
            removed = True
        else:
            out.append(chunk)
        i += 12 + length
        if kind == b"IEND":
            break
    return b"".join(out) if removed else None


# ── WebP ───────────────────────────────────────────────────────────────────

def strip_webp(data: bytes) -> bytes | None:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    chunks, i, removed = [], 12, False
    while i + 8 <= len(data):
        kind = data[i:i + 4]
        size = struct.unpack("<I", data[i + 4:i + 8])[0]
        chunk = data[i:i + 8 + size + (size & 1)]
        if kind in (b"EXIF", b"XMP "):
            removed = True
        else:
            chunks.append(chunk)
        i += 8 + size + (size & 1)
    if not removed:
        return None
    body = b""
    for chunk in chunks:
        if chunk[:4] == b"VP8X":                         # clear the EXIF (bit 3) and XMP (bit 2) flags
            chunk = chunk[:8] + bytes([chunk[8] & ~0x0C]) + chunk[9:]
        body += chunk
    return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body


def strip_metadata(data: bytes) -> bytes | None:
    """The same image without metadata, or None when it has none (or is not
    a format this handles)."""
    for strip in (strip_jpeg, strip_png, strip_webp):
        try:
            cleaned = strip(data)
        except (struct.error, IndexError):
            return None
        if cleaned is not None:
            return cleaned
    return None


# ── where the photos are ──────────────────────────────────────────────────

def local_files(folder: Path = UPLOADS):
    return sorted(p for p in folder.glob("*") if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))


_CLOUDINARY_PATH = re.compile(r"^/(?P<cloud>[^/]+)/image/upload/(?:v\d+/)?(?P<public_id>.+)\.(?P<ext>[A-Za-z0-9]+)$")


def cloudinary_photos(session, cloud_name: str) -> dict[str, str]:
    """{public_id: url} for every Cloudinary photo the database links to."""
    from sqlalchemy import select
    from .models import Comment, Post, User
    urls = set()
    for column in (Post.image_url, Comment.media_url, User.profile_image):
        urls.update(u for u in session.scalars(select(column).where(column.like("https://res.cloudinary.com/%"))) if u)
    found = {}
    for url in urls:
        parts = urlsplit(url)
        match = _CLOUDINARY_PATH.match(parts.path)
        if parts.hostname == "res.cloudinary.com" and match and match["cloud"] == cloud_name:
            found[match["public_id"]] = url
    return found


def run(apply: bool, *, folder: Path = UPLOADS, session=None, settings=None, fetch=None, upload=None, out=print) -> dict[str, int]:
    counts = {"local_checked": 0, "local_with_metadata": 0, "cloud_checked": 0, "cloud_with_metadata": 0, "rewritten": 0, "failed": 0}
    for path in local_files(folder):
        counts["local_checked"] += 1
        cleaned = strip_metadata(path.read_bytes())
        if cleaned is None:
            continue
        counts["local_with_metadata"] += 1
        if apply:
            temporary = path.with_suffix(path.suffix + ".tmp")
            temporary.write_bytes(cleaned)
            temporary.replace(path)                       # whole file or nothing
            counts["rewritten"] += 1
    if settings is not None and settings.cloudinary_cloud_name and session is not None:
        for public_id, url in sorted(cloudinary_photos(session, settings.cloudinary_cloud_name).items()):
            counts["cloud_checked"] += 1
            try:
                cleaned = strip_metadata(fetch(url))
                if cleaned is None:
                    continue
                counts["cloud_with_metadata"] += 1
                if apply:
                    upload(cleaned, public_id)
                    counts["rewritten"] += 1
            except Exception as error:                    # one photo that fails does not stop the rest
                counts["failed"] += 1
                out(f"  could not clean {public_id}: {type(error).__name__}: {error}")
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="rewrite the photos (default: count only)")
    args = parser.parse_args(argv)
    from .config import get_settings
    from .database import SessionLocal
    settings = get_settings()
    fetch = upload = None
    if settings.cloudinary_cloud_name and settings.cloudinary_api_key and settings.cloudinary_api_secret:
        import cloudinary
        import cloudinary.uploader
        import httpx
        cloudinary.config(cloud_name=settings.cloudinary_cloud_name, api_key=settings.cloudinary_api_key,
                          api_secret=settings.cloudinary_api_secret, secure=True)

        def fetch(url):
            response = httpx.get(url, timeout=60, follow_redirects=True)
            response.raise_for_status()
            return response.content

        def upload(data, public_id):
            cloudinary.uploader.upload(data, public_id=public_id, overwrite=True, invalidate=True, resource_type="image")
    with SessionLocal() as session:
        counts = run(args.apply, session=session, settings=settings if fetch else None, fetch=fetch, upload=upload)
    print(f"Local photos: {counts['local_checked']} checked, {counts['local_with_metadata']} with location or camera details.")
    if fetch:
        print(f"Cloudinary photos: {counts['cloud_checked']} checked, {counts['cloud_with_metadata']} with location or camera details.")
    else:
        print("Cloudinary: not configured here (CLOUDINARY_* settings), skipped.")
    if args.apply:
        print(f"Rewritten without them: {counts['rewritten']}. Failed: {counts['failed']}.")
    elif counts["local_with_metadata"] or counts["cloud_with_metadata"]:
        print("Nothing changed. Back up uploads/ and run again with --apply.")
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
