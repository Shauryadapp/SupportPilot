import pytest

from app.modules.documents.chunking import chunk_text


def test_short_text_is_one_chunk():
    assert chunk_text("A short note.") == ["A short note."]


def test_empty_text_gives_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("   \n\n  ") == []


def test_paragraphs_are_grouped_up_to_the_size_limit():
    paragraphs = [f"Paragraph number {i} " + "word " * 20 for i in range(6)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, size=300, overlap=20)

    assert len(chunks) > 1
    assert all(len(chunk) <= 300 for chunk in chunks)
    # Nothing is lost: every paragraph's marker survives somewhere.
    joined = "\n\n".join(chunks)
    assert all(f"Paragraph number {i}" in joined for i in range(6))


def test_long_paragraph_is_split_with_overlap_and_no_lost_words():
    words = [f"w{i}" for i in range(400)]
    text = " ".join(words)

    chunks = chunk_text(text, size=200, overlap=40)

    assert len(chunks) > 3
    assert all(0 < len(chunk) <= 200 for chunk in chunks)
    covered = set(" ".join(chunks).split())
    assert covered == set(words)
    # Consecutive chunks share some text, so context is not cut mid-thought.
    assert set(chunks[0].split()) & set(chunks[1].split())


def test_chunking_is_deterministic():
    text = ("Sentence one. " * 100).strip()
    assert chunk_text(text, size=150, overlap=20) == chunk_text(
        text, size=150, overlap=20
    )


@pytest.mark.parametrize("size, overlap", [(0, 0), (100, -1), (100, 50), (100, 80)])
def test_invalid_settings_are_rejected(size, overlap):
    with pytest.raises(ValueError):
        chunk_text("some text", size=size, overlap=overlap)
