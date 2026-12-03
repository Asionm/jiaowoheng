"""共享媒体资产用例：保存图片字节与资产行。

健康识图等模块只允许通过本 public.py 使用；直接拼 SQL 或写文件都不得绕过这里。
"""

import mimetypes
from pathlib import Path
from uuid import UUID, uuid4

import psycopg

from app.core.config import settings

ALLOWED_IMAGE_MIME = ("image/jpeg", "image/png", "image/webp")
MAX_IMAGE_BYTES = 4 * 1024 * 1024

_EXTENSION_BY_MIME = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


class InvalidImage(ValueError):
    """图片不满足大小或类型约束。"""


def save_image(conn: psycopg.Connection, user_id: UUID, mime_type: str, data: bytes) -> UUID:
    """保存一张图片：先落资产行，再把字节写到本地存储目录。"""
    mime = (mime_type or "").lower().split(";")[0].strip()
    if mime not in ALLOWED_IMAGE_MIME:
        raise InvalidImage("仅支持 JPG、PNG 或 WebP 图片")
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise InvalidImage("图片大小需在 4MB 以内")

    asset_id = uuid4()
    extension = _EXTENSION_BY_MIME[mime]
    storage_key = f"{user_id}/{asset_id}{extension}"
    conn.execute(
        """INSERT INTO media.assets(id,user_id,storage_key,mime_type,size_bytes,status)
        VALUES (%s,%s,%s,%s,%s,'ready')""",
        (asset_id, user_id, storage_key, mime, len(data)),
    )
    directory = Path(settings.media_dir) / str(user_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{asset_id}{extension}").write_bytes(data)
    return asset_id


def asset_exists(conn: psycopg.Connection, user_id: UUID, asset_id: UUID) -> bool:
    row = conn.execute(
        "SELECT 1 FROM media.assets WHERE id=%s AND user_id=%s AND status='ready'",
        (asset_id, user_id),
    ).fetchone()
    return row is not None


def load_image(conn: psycopg.Connection, user_id: UUID, asset_id: UUID) -> tuple[str, bytes] | None:
    """读取本人名下的图片资产；不存在或不属于该用户时返回 None。"""
    row = conn.execute(
        """SELECT storage_key,mime_type FROM media.assets
        WHERE id=%s AND user_id=%s AND status='ready'""",
        (asset_id, user_id),
    ).fetchone()
    if row is None:
        return None
    path = Path(settings.media_dir) / row["storage_key"]
    if not path.is_file():
        return None
    return row["mime_type"], path.read_bytes()


def guess_mime(filename: str) -> str:
    """按文件名推断 MIME，识别不了时按 JPEG 兜底（客户端会再校验）。"""
    mime = mimetypes.guess_type(filename)[0]
    if mime in ALLOWED_IMAGE_MIME:
        return mime
    return "image/jpeg"


__all__ = [
    "ALLOWED_IMAGE_MIME",
    "InvalidImage",
    "MAX_IMAGE_BYTES",
    "asset_exists",
    "guess_mime",
    "load_image",
    "save_image",
]
