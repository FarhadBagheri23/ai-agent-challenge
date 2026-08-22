"""Ingestion is where most RAG failures start, so this is where the tests are."""

import pytest

from app.ingestion.chunker import chunk_sections, content_hash
from app.ingestion.parser import Section, UnsupportedFileError, parse

MARKDOWN = b"""# Title

First paragraph.

## Setup

Install it.

## Usage

Run it.
"""


def test_markdown_splits_on_headings() -> None:
    sections = parse("guide.md", MARKDOWN)

    assert [section.section for section in sections] == ["Title", "Setup", "Usage"]
    assert sections[1].text == "Install it."


def test_plain_text_is_one_section() -> None:
    sections = parse("notes.txt", b"just some notes")

    assert len(sections) == 1 and sections[0].section == ""


def test_unknown_extension_is_refused() -> None:
    with pytest.raises(UnsupportedFileError):
        parse("payload.exe", b"MZ")


def test_chunks_keep_their_heading_and_page() -> None:
    sections = [Section(text="a" * 100, section="Setup", page=7)]

    chunks = chunk_sections(sections, target=1000, overlap=100)

    assert len(chunks) == 1
    assert chunks[0].section == "Setup" and chunks[0].page == 7


def test_chunks_never_merge_across_sections() -> None:
    sections = [Section(text="short", section="A"), Section(text="also short", section="B")]

    chunks = chunk_sections(sections, target=1000, overlap=100)

    # Both would fit in one chunk by size. They must not be merged: a chunk
    # spanning two topics answers neither question well.
    assert [chunk.section for chunk in chunks] == ["A", "B"]


def test_long_text_is_split_with_overlap() -> None:
    paragraphs = "\n\n".join(f"paragraph number {index} " * 10 for index in range(20))

    chunks = chunk_sections([Section(text=paragraphs)], target=400, overlap=60)

    assert len(chunks) > 1
    assert all(len(chunk.text) <= 900 for chunk in chunks)
    # The tail of one chunk reappears at the head of the next, so a sentence cut
    # in half is still whole somewhere.
    assert any(chunks[0].text[-30:] in chunks[1].text for _ in [0])


def test_a_paragraph_longer_than_the_target_is_still_cut() -> None:
    chunks = chunk_sections([Section(text="x" * 5000)], target=500, overlap=50)

    assert len(chunks) > 1
    assert all(len(chunk.text) <= 1000 for chunk in chunks)


def test_identical_text_hashes_identically() -> None:
    """Re-ingesting a document must not duplicate vectors, and this is what the
    unique index keys on."""
    chunks = chunk_sections([Section(text="same body")], target=500, overlap=50)

    assert chunks[0].content_hash == content_hash("same body")
    assert content_hash("same body") != content_hash("other body")


def test_empty_input_produces_no_chunks() -> None:
    assert chunk_sections([Section(text="   \n\n  ")], target=500, overlap=50) == []
