import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from test_knowledge_uploads import docx_bytes

from app.services.text_processing import ProcessingError, Section, extract, split


def test_markdown_headings_chunks_overlap_and_unicode():
    text = "# VPN\n\n" + "密码重置请联系 IT。" * 90 + "\n# 报销\n提交发票。"
    chunks = split(extract(text.encode(), "guide.md", "text/markdown"))
    assert len(chunks) > 2
    assert all(0 < len(c["content"]) <= 420 for c in chunks)
    assert chunks[0]["section_title"] == "VPN"
    assert chunks[-1]["section_title"] == "报销"
    assert chunks[0]["content"][-30:] in chunks[1]["content"]
    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))


def test_pdf_scan_fails_without_fake_text():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    stream = io.BytesIO()
    writer.write(stream)
    with pytest.raises(ProcessingError, match="NO_EXTRACTABLE_TEXT"):
        extract(stream.getvalue(), "scan.pdf", "application/pdf")


def test_page_boundaries_and_empty_content():
    chunks = split([Section("page one", 1), Section("page two", 2)])
    assert [c["page_number"] for c in chunks] == [1, 2]
    with pytest.raises(ProcessingError):
        split([Section("\x00 \n")])


def test_text_limit():
    with pytest.raises(ProcessingError, match="DOCUMENT_TOO_LARGE"):
        extract(("中" * 100001).encode(), "huge.txt", "text/plain")


def test_docx_and_pdf_real_text_extraction():
    assert (
        split(
            extract(
                docx_bytes(),
                "guide.docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        )[0]["content"]
        == "Guide"
    )
    writer = PdfWriter()
    for text in ("Reset VPN password", "Contact help desk"):
        page = writer.add_blank_page(width=300, height=300)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    data = io.BytesIO()
    writer.write(data)
    chunks = split(extract(data.getvalue(), "guide.pdf", "application/pdf"))
    assert [c["page_number"] for c in chunks] == [1, 2]
    assert chunks[0]["content"] == "Reset VPN password"
