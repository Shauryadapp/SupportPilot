import pytest

from app.core.config import settings
from app.modules.documents.extract import (
    PDF,
    EmptyDocumentError,
    UnsupportedFileError,
    detect_type,
    extract_text,
)
from tests.helpers import make_pdf


@pytest.mark.parametrize(
    "filename, expected",
    [
        ("faq.txt", "text/plain"),
        ("README.MD", "text/markdown"),
        ("manual.PDF", PDF),
    ],
)
def test_type_comes_from_the_extension(filename, expected):
    assert detect_type(filename) == expected


@pytest.mark.parametrize(
    "filename", ["virus.exe", "photo.png", "noextension", "a.txt.exe"]
)
def test_unsupported_extensions_are_rejected(filename):
    with pytest.raises(UnsupportedFileError):
        detect_type(filename)


def test_plain_text_is_extracted_and_cleaned():
    data = b"Hello  \n\n\n\nWorld  "
    assert extract_text(data, "text/plain") == "Hello\n\nWorld"


def test_utf8_bom_and_unicode_are_handled():
    data = "\ufeffCafé résumé".encode()
    assert extract_text(data, "text/plain") == "Café résumé"


def test_binary_data_is_rejected_as_text():
    with pytest.raises(UnsupportedFileError):
        extract_text(b"\x89PNG\r\n\x1a\n\x00\x00", "text/plain")


def test_non_utf8_text_is_rejected():
    with pytest.raises(UnsupportedFileError):
        extract_text("naïve".encode("latin-1"), "text/plain")


def test_whitespace_only_file_is_empty():
    with pytest.raises(EmptyDocumentError):
        extract_text(b"  \n\n  \t ", "text/plain")


def test_pdf_text_is_extracted():
    text = extract_text(make_pdf("Refunds take five business days"), PDF)
    assert "Refunds take five business days" in text


def test_pdf_without_text_is_reported_as_empty():
    with pytest.raises(EmptyDocumentError):
        extract_text(make_pdf(""), PDF)


def test_fake_pdf_is_rejected():
    with pytest.raises(UnsupportedFileError):
        extract_text(b"this is not a pdf", PDF)


def test_corrupt_pdf_is_rejected_cleanly():
    with pytest.raises(UnsupportedFileError):
        extract_text(b"%PDF-1.4\ngarbage that is not a pdf at all", PDF)


def test_pdf_page_limit_is_enforced(monkeypatch):
    monkeypatch.setattr(settings, "max_pdf_pages", 0)
    with pytest.raises(UnsupportedFileError):
        extract_text(make_pdf("one page"), PDF)
