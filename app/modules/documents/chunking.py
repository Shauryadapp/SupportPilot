"""Split text into chunks small enough to embed and to fit in an LLM prompt."""

import re

DEFAULT_CHUNK_SIZE = 1000
DEFAULT_OVERLAP = 150


def _split_long(text: str, size: int, overlap: int) -> list[str]:
    """Hard-split one long paragraph into windows that overlap, cutting at spaces."""
    if len(text) <= size:
        return [text]
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = text.rfind(" ", start + size // 2, end)
            if cut != -1:
                end = cut
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return pieces


def chunk_text(
    text: str, size: int = DEFAULT_CHUNK_SIZE, overlap: int = DEFAULT_OVERLAP
) -> list[str]:
    """Group paragraphs into chunks of at most `size` characters.

    Paragraph boundaries are kept where possible. A paragraph longer than `size`
    is split into overlapping windows so no sentence loses all of its context.
    """
    if size <= 0 or overlap < 0 or overlap >= size // 2:
        raise ValueError("overlap must be non-negative and less than half of size")

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        for piece in _split_long(paragraph, size, overlap):
            if current and len(current) + 2 + len(piece) > size:
                chunks.append(current)
                current = ""
            current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks
