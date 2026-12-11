"""Private image storage. Paths and confirmed manifests are server generated."""

import hashlib
import io
import re
import warnings
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException, Response
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select

from app.models import UploadedFile

MAX_BYTES = 5 * 1024 * 1024


def validate_image(data: bytes, filename: str, declared: str) -> str:
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413, "图片不能为空且每个不能超过 5 MB")
    if (
        len(filename) > 255
        or not filename.strip()
        or any(c in filename for c in "/\\\r\n\x00")
        or any(ord(c) < 32 for c in filename)
    ):
        raise HTTPException(422, "图片文件名不合法")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                media = {"PNG": "image/png", "JPEG": "image/jpeg"}.get(image.format)
                if not media or image.width * image.height > 16_000_000:
                    raise HTTPException(422, "仅支持不超过 1600 万像素的 PNG 或 JPG 图片")
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.load()
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise HTTPException(422, "图片损坏或实际内容不是有效的 PNG/JPG") from error
    suffix = Path(filename).suffix.lower()
    if suffix not in ({".png"} if media == "image/png" else {".jpg", ".jpeg"}):
        raise HTTPException(422, "图片扩展名与实际格式不匹配")
    if declared not in {media, "application/octet-stream"}:
        raise HTTPException(422, "上传声明的格式与图片实际格式不匹配")
    return media


def storage_path(root: Path, key: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}\.bin", key):
        raise HTTPException(503, "附件存储记录异常")
    target = root.resolve() / key
    if target.resolve().parent != root.resolve():
        raise HTTPException(503, "附件存储路径异常")
    return target


def content(root, metadata):
    try:
        data = storage_path(root, metadata.storage_key).read_bytes()
    except OSError as error:
        raise HTTPException(503, "附件暂时无法读取，请联系管理员") from error
    if len(data) != metadata.size_bytes or hashlib.sha256(data).hexdigest() != metadata.sha256:
        raise HTTPException(503, "附件完整性检查失败，请联系管理员")
    return Response(
        data,
        media_type=metadata.media_type,
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(metadata.filename, safe=""),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


def upload_view(row):
    return {
        "id": row.id,
        "filename": row.filename,
        "media_type": row.media_type,
        "size_bytes": row.size_bytes,
        "expires_at": row.expires_at,
    }


async def claimed_manifest(db, context, ids):
    rows = (
        list(
            (
                await db.scalars(
                    select(UploadedFile)
                    .where(
                        UploadedFile.organization_id == context.organization.id,
                        UploadedFile.owner_membership_id == context.membership.id,
                        UploadedFile.id.in_(ids),
                    )
                    .order_by(UploadedFile.id)
                    .with_for_update()
                )
            ).all()
        )
        if ids
        else []
    )
    if len(rows) != len(ids):
        raise HTTPException(404, "附件不存在或无权使用")
    by_id = {row.id: row for row in rows}
    ordered = [by_id[id] for id in ids]
    manifest = [
        {
            key: getattr(row, key)
            for key in ("filename", "storage_key", "media_type", "size_bytes", "sha256")
        }
        for row in ordered
    ]
    return ordered, manifest
