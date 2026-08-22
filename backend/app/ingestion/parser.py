import io
from dataclasses import dataclass
from pathlib import PurePath

from docx import Document as DocxDocument
from pypdf import PdfReader


class UnsupportedFileError(Exception):
    code = "unsupported_file"
    message = "Upload a .pdf, .docx, .md or .txt file."


@dataclass(frozen=True, slots=True)
class Section:
    """A piece of a document that still knows where it came from. Page and
    heading survive all the way to the citation the user sees."""

    text: str
    section: str = ""
    page: int | None = None


def _pdf(data: bytes) -> list[Section]:
    reader = PdfReader(io.BytesIO(data))
    pages = ((number, page.extract_text() or "") for number, page in enumerate(reader.pages, 1))
    return [Section(text=text.strip(), page=number) for number, text in pages if text.strip()]


def _docx(data: bytes) -> list[Section]:
    """Word carries its own headings - use them instead of guessing."""
    sections: list[Section] = []
    heading = ""
    for paragraph in DocxDocument(io.BytesIO(data)).paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        if paragraph.style is not None and str(paragraph.style.name).startswith("Heading"):
            heading = text
            continue
        sections.append(Section(text=text, section=heading))
    return sections


def _markdown(data: bytes) -> list[Section]:
    sections: list[Section] = []
    heading = ""
    body: list[str] = []

    def flush() -> None:
        joined = "\n".join(body).strip()
        if joined:
            sections.append(Section(text=joined, section=heading))
        body.clear()

    for line in data.decode("utf-8", errors="replace").splitlines():
        if line.startswith("#"):
            flush()
            heading = line.lstrip("#").strip()
        else:
            body.append(line)
    flush()
    return sections


def parse(filename: str, data: bytes) -> list[Section]:
    """Structure-aware from the first step. Most RAG failures start here, not in
    the model: a blind character split throws away the headings you would have
    cited."""
    match PurePath(filename).suffix.lower():
        case ".pdf":
            return _pdf(data)
        case ".docx":
            return _docx(data)
        case ".md" | ".txt" | ".markdown":
            return _markdown(data)
        case _:
            raise UnsupportedFileError
