"""Bounded plain-text extraction; no OCR, macros, or external resource fetching."""

import io
import re
from dataclasses import dataclass
from zipfile import ZipFile

from defusedxml import ElementTree
from pypdf import PdfReader

from app.services.document_files import validate_document

MAX_TEXT = 100_000
CHUNK_SIZE = 420
OVERLAP = 60


class ProcessingError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Section:
    text: str
    page: int | None = None
    heading: str | None = None


def extract(data: bytes, filename: str, media_type: str) -> list[Section]:
    validate_document(data, filename, media_type)
    sections = []
    if media_type == "application/pdf":
        reader = PdfReader(io.BytesIO(data))
        text_length = 0
        if len(reader.pages) > 500:
            raise ProcessingError("DOCUMENT_TOO_LARGE")
        for index, page in enumerate(reader.pages):
            # Refuse huge content streams before expensive text extraction.
            stream = page.get_contents()
            if stream and len(stream.get_data()) > 10 * 1024 * 1024:
                raise ProcessingError("DOCUMENT_TOO_LARGE")
            page_text = page.extract_text() or ""
            text_length += len(page_text)
            if text_length > MAX_TEXT:
                raise ProcessingError("DOCUMENT_TOO_LARGE")
            sections.append(Section(page_text, index + 1))
    elif filename.lower().endswith(".docx"):
        with ZipFile(io.BytesIO(data)) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
        namespace = root.tag.split("}")[0] + "}"
        heading = None
        for paragraph in root.iter(namespace + "p"):
            text = "".join(n.text or "" for n in paragraph.iter(namespace + "t"))
            style = paragraph.find(f"{namespace}pPr/{namespace}pStyle")
            if style is not None and re.search(
                r"heading|标题", style.get(namespace + "val", ""), re.I
            ):
                heading = text[:255]
            if text.strip():
                sections.append(Section(text, heading=heading))
    else:
        text = data.decode("utf-8-sig")
        if filename.lower().endswith(".md"):
            heading, lines = None, []
            fenced = False
            for line in text.splitlines():
                if re.match(r"^\s*(```|~~~)", line):
                    fenced = not fenced
                match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line) if not fenced else None
                if match:
                    sections.append(Section("\n".join(lines), heading=heading))
                    heading, lines = match[1][:255], [line]
                else:
                    lines.append(line)
            sections.append(Section("\n".join(lines), heading=heading))
        else:
            sections.append(Section(text))
    if sum(len(s.text) for s in sections) > MAX_TEXT:
        raise ProcessingError("DOCUMENT_TOO_LARGE")
    if not any(s.text.strip() for s in sections):
        raise ProcessingError("NO_EXTRACTABLE_TEXT")
    return sections


def split(sections: list[Section]) -> list[dict]:
    # Merge paragraphs sharing a page/heading, preserve boundaries for citations.
    groups: list[Section] = []
    for section in sections:
        cleaned = section.text.replace("\x00", "").strip()
        if not cleaned:
            continue
        if groups and (groups[-1].page, groups[-1].heading) == (section.page, section.heading):
            previous = groups.pop()
            cleaned = previous.text + "\n\n" + cleaned
        groups.append(Section(cleaned, section.page, section.heading))
    chunks = []
    for section in groups:
        start = 0
        while start < len(section.text):
            end = min(start + CHUNK_SIZE, len(section.text))
            if end < len(section.text):
                boundary = max(
                    section.text.rfind(c, start + CHUNK_SIZE // 2, end)
                    for c in ("\n", "。", "！", "？", ". ", "；")
                )
                if boundary >= 0:
                    end = boundary + 1
            content = section.text[start:end].strip()
            if content:
                chunks.append(
                    {
                        "chunk_index": len(chunks),
                        "content": content,
                        "page_number": section.page,
                        "section_title": section.heading,
                        "attributes": {
                            "start": start,
                            "end": end,
                            "splitter": "chars-420-overlap-60-v1",
                        },
                    }
                )
            if end == len(section.text):
                break
            start = max(start + 1, end - OVERLAP)
    if len(chunks) > 1000:
        raise ProcessingError("DOCUMENT_TOO_LARGE")
    if not chunks:
        raise ProcessingError("NO_EXTRACTABLE_TEXT")
    return chunks
