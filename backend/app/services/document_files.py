"""Upload-time structure checks only. Text extraction and indexing are separate stages."""

import io
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from fastapi import HTTPException
from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_BYTES = 20 * 1024 * 1024
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


def validate_document(data: bytes, filename: str, declared: str) -> str:
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413, "文档不能为空且不能超过 20 MB")
    if (
        len(filename) > 255
        or not filename.strip()
        or any(c in filename for c in "/\\\r\n\x00")
        or any(ord(c) < 32 for c in filename)
    ):
        raise HTTPException(422, "文档文件名不合法")
    suffix = Path(filename).suffix.lower()
    media = MEDIA_TYPES.get(suffix)
    if media is None:
        raise HTTPException(422, "仅支持 PDF、DOCX、UTF-8 TXT 和 MD")
    allowed = {media, "application/octet-stream", ""}
    if suffix in {".txt", ".md"}:
        allowed.update({"text/plain", "text/markdown"})
    if declared not in allowed:
        raise HTTPException(422, "文档声明格式与扩展名不匹配")
    try:
        if suffix == ".pdf":
            if not data.startswith(b"%PDF-"):
                raise ValueError("Invalid PDF signature")
            reader = PdfReader(io.BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise HTTPException(422, "暂不支持加密 PDF，请先提供未加密版本")
            if not len(reader.pages):
                raise ValueError("Empty PDF")
        elif suffix == ".docx":
            with ZipFile(io.BytesIO(data)) as archive:
                items = archive.infolist()
                names = [item.filename for item in items]
                if len(items) > 10000 or sum(item.file_size for item in items) > 100 * 1024 * 1024:
                    raise ValueError("Expanded DOCX too large")
                if len(set(names)) != len(names) or any(item.flag_bits & 1 for item in items):
                    raise ValueError("Duplicate or encrypted ZIP entries")
                required = {"[Content_Types].xml", "word/document.xml", "_rels/.rels"}
                if not required.issubset(names) or any(
                    "vbaproject" in name.lower() for name in names
                ):
                    raise ValueError("Not a macro-free DOCX package")
                for name in required:
                    if archive.getinfo(name).file_size > 10 * 1024 * 1024:
                        raise ValueError("DOCX XML part too large")
                if archive.testzip() is not None:
                    raise ValueError("Broken ZIP CRC")
                types = ElementTree.fromstring(archive.read("[Content_Types].xml"))
                document_type = (
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document.main+xml"
                )
                if (
                    types.tag
                    != "{http://schemas.openxmlformats.org/package/2006/content-types}Types"
                    or not any(
                        item.attrib.get("ContentType") == document_type
                        and item.attrib.get("PartName") == "/word/document.xml"
                        for item in types
                    )
                ):
                    raise ValueError("Invalid Word content type")
                root = ElementTree.fromstring(archive.read("word/document.xml"))
                if root.tag not in {
                    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document",
                    "{http://purl.oclc.org/ooxml/wordprocessingml/main}document",
                }:
                    raise ValueError("Invalid Word XML")
                relationships = ElementTree.fromstring(archive.read("_rels/.rels"))
                relation_types = {
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
                    "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument",
                }
                if (
                    relationships.tag
                    != "{http://schemas.openxmlformats.org/package/2006/relationships}Relationships"
                    or not any(
                        item.attrib.get("Type") in relation_types
                        and item.attrib.get("Target") in {"word/document.xml", "/word/document.xml"}
                        and item.attrib.get("TargetMode", "Internal") == "Internal"
                        for item in relationships
                    )
                ):
                    raise ValueError("Invalid main document relationship")
        else:
            if data.startswith((b"%PDF-", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8")):
                raise ValueError("Binary format disguised as text")
            text = data.decode("utf-8-sig")
            if not text.strip() or any(ord(c) < 32 and c not in "\t\r\n\f" for c in text):
                raise ValueError("Empty or binary text")
    except (
        ValueError,
        UnicodeDecodeError,
        PdfReadError,
        BadZipFile,
        KeyError,
        OSError,
        EOFError,
        ElementTree.ParseError,
        DefusedXmlException,
        NotImplementedError,
        RecursionError,
    ) as error:
        raise HTTPException(
            422, "文档损坏、格式不符或不是支持的有效文档；TXT/MD 请使用 UTF-8 编码"
        ) from error
    return media
