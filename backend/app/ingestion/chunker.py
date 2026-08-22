import hashlib
from dataclasses import dataclass

from app.ingestion.parser import Section

# ponytail: characters, not tokens. A tokeniser dependency buys accuracy nobody
# is using.
#
# Measured 2026-08-21 against the gateway on real Liara pages: Persian docs run
# 3.2-3.6 chars/token, English prose 4.5. So 4 is ~18% optimistic here and a
# 2400-char chunk is nearer 700 tokens than 600 - close enough, and mostly moot,
# because most Liara pages are under 2400 chars and become a single chunk.
CHARS_PER_TOKEN = 4


@dataclass(frozen=True, slots=True)
class Chunk:
    text: str
    section: str
    page: int | None
    content_hash: str

    @property
    def approx_tokens(self) -> int:
        return len(self.text) // CHARS_PER_TOKEN


def content_hash(text: str) -> str:
    """Re-ingesting the same document must not duplicate vectors."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split(text: str, target: int, overlap: int) -> list[str]:
    """Pack paragraphs up to `target`, then start the next piece `overlap`
    characters back so a sentence cut in half still appears whole somewhere."""
    pieces: list[str] = []
    current = ""

    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if current and len(current) + len(paragraph) + 2 > target:
            pieces.append(current)
            current = (current[-overlap:] + "\n\n" + paragraph) if overlap else paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph

    # A single paragraph longer than the target still has to be cut somewhere.
    out: list[str] = []
    for piece in [*pieces, current]:
        if not piece.strip():
            continue
        while len(piece) > target * 2:
            out.append(piece[:target])
            piece = piece[max(0, target - overlap) :]
        out.append(piece)
    return out


def chunk_sections(sections: list[Section], target: int, overlap: int) -> list[Chunk]:
    """Sections never merge across headings or pages: a chunk that spans two
    topics is a chunk that answers neither question well."""
    chunks: list[Chunk] = []
    for section in sections:
        for text in _split(section.text, target, overlap):
            body = text.strip()
            if body:
                chunks.append(
                    Chunk(
                        text=body,
                        section=section.section,
                        page=section.page,
                        content_hash=content_hash(body),
                    )
                )
    return chunks
