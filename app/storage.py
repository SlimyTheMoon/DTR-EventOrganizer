"""Screenshots are downloaded once and stored on the media volume.

Discord CDN links expire, so storing only the link would lose the proof.
Files are named by their SHA-256, which also de-duplicates re-uploads.
"""
import hashlib
import mimetypes
import os
from pathlib import Path

from . import config
from .models import utcnow

ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif"}


class UploadError(ValueError):
    pass


def media_root() -> Path:
    root = Path(config.MEDIA_DIR).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_bytes(data: bytes, mime: str, original_name: str = "") -> dict:
    mime = (mime or "").split(";")[0].strip().lower()
    if mime not in ALLOWED_MIME:
        raise UploadError(f"'{original_name or 'file'}' is not an image (png, jpg, webp or gif).")
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise UploadError(f"'{original_name}' is larger than {config.MAX_UPLOAD_MB} MB.")
    digest = hashlib.sha256(data).hexdigest()
    ext = mimetypes.guess_extension(mime) or ".bin"
    now = utcnow()
    rel = f"{now:%Y}/{now:%m}/{digest}{ext}"
    target = media_root() / rel
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, target)
    return {"path": rel, "sha256": digest, "mime": mime, "size": len(data),
            "original_name": original_name[:255]}


def resolve(rel: str) -> Path | None:
    """Absolute path for a stored file, or None if it escapes the media folder."""
    root = media_root()
    p = (root / rel).resolve()
    if root not in p.parents or not p.is_file():
        return None
    return p
