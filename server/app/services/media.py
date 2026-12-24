"""Pictures on disk, under one folder per organization."""

import uuid
from datetime import datetime
from pathlib import Path

from ..core.config import get_settings


class BadImage(ValueError):
    pass


def check_image(data: bytes, limit: int = 8_000_000) -> str:
    if not data:
        raise BadImage("The picture is empty")
    if len(data) > limit:
        raise BadImage(f"The picture is larger than {limit // 1_000_000} MB")
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    raise BadImage("Use a JPEG or PNG picture")


def save(org_id: str, folder: str, data: bytes, when: datetime | None = None) -> str:
    ext = check_image(data)
    day = when.strftime("%Y-%m-%d") if when else "current"
    rel = Path(org_id) / folder / day / f"{uuid.uuid4().hex}.{ext}"
    path = get_settings().media_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return rel.as_posix()


def resolve(rel: str) -> Path | None:
    """Only names produced by save() come from the database; still refuse anything outside the folder."""
    root = get_settings().media_dir.resolve()
    path = (root / rel).resolve()
    return path if rel and path.is_relative_to(root) and path.is_file() else None


def delete(rel: str):
    path = resolve(rel)
    if path:
        path.unlink(missing_ok=True)
