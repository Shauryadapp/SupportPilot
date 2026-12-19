"""Turn an uploaded file into plain text. Uploaded files are untrusted input."""

import io
import re

from pypdf import PdfReader

from app.core.config import settings

PDF = "application/pdf"
EXTENSIONS = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".pdf": PDF,
}


class UnsupportedFileError(Exception):
    """The file type is not supported or the file cannot be read."""


class EmptyDocumentError(Exception):
    """The file was readable but contains no text."""


def detect_type(filename: str) -> str:
    """Decide the content type from the file extension (never from the client header)."""
    lowered = filename.lower()
    for extension, content_type in EXTENSIONS.items():
        if lowered.endswith(extension):
            return content_type
    supported = ", ".join(EXTENSIONS)
    raise UnsupportedFileError(f"Unsupported file type. Supported types: {supported}")


def _clean(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf(data: bytes) -> str:
    if not data.startswith(b"%PDF-"):
        raise UnsupportedFileError("The file is not a valid PDF")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UnsupportedFileError("Password-protected PDFs are not supported")
        if len(reader.pages) > settings.max_pdf_pages:
            raise UnsupportedFileError(
                f"PDFs are limited to {settings.max_pdf_pages} pages"
            )
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    except UnsupportedFileError:
        raise
    except Exception as exc:
        raise UnsupportedFileError("Could not read this PDF") from exc


def _extract_plain_text(data: bytes) -> str:
    if b"\x00" in data:
        raise UnsupportedFileError("The file looks like binary data, not text")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UnsupportedFileError("Text files must be UTF-8 encoded") from exc


def extract_text(data: bytes, content_type: str) -> str:
    raw = _extract_pdf(data) if content_type == PDF else _extract_plain_text(data)
    text = _clean(raw)
    if not text:
        raise EmptyDocumentError(
            "No text found in the file. Scanned PDFs need OCR, which is not supported"
        )
    return text
