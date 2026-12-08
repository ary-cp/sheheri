"""Uploaded images are decoded and written again from their pixels only.

A phone photo carries the exact position it was taken at (EXIF GPS), the
phone's make and model and the time, and anyone who opens the image can read
them: a photo taken at home tells strangers where the author lives, whatever
the post itself says. Every upload is therefore decoded, turned the right way
up, shrunk to at most MAX_SIDE pixels on its long edge and encoded again with
no metadata at all. Re-encoding also turns a file that is an image and a script
at the same time (a "polyglot") into a plain image, and the smaller files load
faster on a slow mobile connection.

Pillow is imported when an image arrives: the API still starts without it, and
uploads are then refused (never stored as they came).
"""
from __future__ import annotations

from io import BytesIO

MAX_SIDE = 2048                 # pixels, long edge
MAX_PIXELS = 40_000_000         # refuse larger images before decoding them (decompression bombs)
MAX_FRAMES = 120                # animated GIFs
MAX_ANIMATION_PIXELS = 60_000_000
JPEG_QUALITY = 85

OUTPUT = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp"), "GIF": ("image/gif", "gif")}
# Pillow reads only these formats: no other decoder (TIFF, EPS, PDF, XBM, MIC,
# MSP, ...) ever sees an upload, whatever the file pretends to be.
FORMATS = tuple(OUTPUT)
# GIF comments are dropped anyway. Pillow 12 took time growing with the square
# of their number to open a file: 30,000 comment blocks (7.8 MB) took 9 s per
# open, twice per upload (CVE-2026-112401, fixed in Pillow 13.0.0, which needs
# Python 3.11). A real GIF has none or one.
MAX_GIF_COMMENTS = 64
MAX_GIF_COMMENT_BYTES = 64 * 1024


class ImageRejected(ValueError):
    """The upload is not an image we can accept; the message is for the person."""


class ImageToolMissing(RuntimeError):
    """Pillow is not installed on this server."""


def clean_image(data: bytes) -> tuple[bytes, str, str]:
    """Return (bytes, mime type, file extension) of the cleaned image."""
    try:
        from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError
    except ImportError as error:  # pragma: no cover - depends on the server
        raise ImageToolMissing("Image uploads need Pillow on the server (pip install -r requirements.txt).") from error

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    comments, comment_bytes = gif_comments(data)
    if comments > MAX_GIF_COMMENTS or comment_bytes > MAX_GIF_COMMENT_BYTES:
        raise ImageRejected("This GIF carries too much hidden text (comments). Save it again without them.")
    try:
        with Image.open(BytesIO(data), formats=FORMATS) as probe:
            source_format = probe.format
            width, height = probe.size
            frames = getattr(probe, "n_frames", 1)
            if source_format not in OUTPUT:
                raise ImageRejected("Only JPEG, PNG, WEBP and GIF images are allowed.")
            if width * height > MAX_PIXELS:
                raise ImageRejected("This image is too large. Use one under 40 megapixels.")
            if frames > 1 and (frames > MAX_FRAMES or width * height * frames > MAX_ANIMATION_PIXELS):
                raise ImageRejected("This animation is too long. Use a shorter GIF.")
            probe.verify()
    except ImageRejected:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise ImageRejected("This file is not an image we can read.") from error

    try:
        with Image.open(BytesIO(data), formats=FORMATS) as image:
            if source_format == "GIF" and getattr(image, "n_frames", 1) > 1:
                return _animated_gif(image, ImageSequence), *OUTPUT["GIF"]
            image.load()
            upright = ImageOps.exif_transpose(image)
            upright.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
            return _encode(upright, source_format), *OUTPUT[source_format]
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise ImageRejected("This file is not an image we can read.") from error


def gif_comments(data: bytes) -> tuple[int, int]:
    """(comment blocks, bytes of comment text) of a GIF, read from its block
    structure without decoding anything; (0, 0) for anything else."""
    if len(data) < 13 or not data.startswith((b"GIF87a", b"GIF89a")):
        return 0, 0
    pos, end, count, size = 13, len(data), 0, 0
    if data[10] & 0x80:                                   # global colour table
        pos += 3 * (2 << (data[10] & 0x07))
    while pos < end:
        kind = data[pos]
        pos += 1
        if kind == 0x3B:                                  # trailer
            break
        if kind == 0x21 and pos < end:                    # an extension: label, then sub-blocks
            label = data[pos]
            pos += 1
            count += label == 0xFE
        elif kind == 0x2C and pos + 9 <= end:             # an image: descriptor, colour table, LZW data
            flags = data[pos + 8]
            pos += 9 + (3 * (2 << (flags & 0x07)) if flags & 0x80 else 0) + 1
            label = None
        else:                                             # not a GIF block: Pillow decides
            break
        while pos < end:
            length = data[pos]
            pos += 1
            if length == 0:
                break
            if label == 0xFE:
                size += length
            pos += length
    return count, size


def _pixels_only(image):
    """A copy that carries pixels (and a palette) but none of the source's
    metadata: EXIF, XMP, ICC, text chunks, comments."""
    clean = image.copy()
    clean.info = {}
    return clean


def _encode(image, source_format: str) -> bytes:
    out = BytesIO()
    if image.mode in ("P", "PA", "L", "LA") and "transparency" in image.info:
        image = image.convert("RGBA")       # keep transparent parts transparent once info is dropped
    image = _pixels_only(image)
    if source_format == "JPEG":
        image.convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
    elif source_format == "PNG":
        if image.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            image = image.convert("RGBA")
        image.save(out, "PNG", optimize=True)
    elif source_format == "WEBP":
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
        image.save(out, "WEBP", quality=JPEG_QUALITY, method=4)
    else:   # a still GIF
        image.save(out, "GIF")
    return out.getvalue()


def _animated_gif(image, sequence) -> bytes:
    frames, durations = [], []
    for frame in sequence.Iterator(image):
        durations.append(frame.info.get("duration", 100))
        copy = frame.convert("RGBA")
        copy.thumbnail((MAX_SIDE // 2, MAX_SIDE // 2))
        frames.append(_pixels_only(copy))
    out = BytesIO()
    frames[0].save(out, "GIF", save_all=True, append_images=frames[1:], duration=durations, loop=0, disposal=2)
    return out.getvalue()
