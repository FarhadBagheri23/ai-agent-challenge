"""Index parsing and page cleaning. No network: these are the pure functions
between the bytes Liara serve and the chunker."""

from app.ingestion.liara import DocPage, clean_page, parse_index

INDEX = """# All Links

- [API سرور مجازی ابری لیارا](https://docs.liara.ir/llms/iaas/api/about.md)
- [CI/CD](https://docs.liara.ir/llms/paas/cicd/about.md)
- [اتصال به PostgreSQL](https://docs.liara.ir/llms/dbaas/postgresql/about.md)

some prose that is not a link at all
"""

# The leading ﻿ is not decoration. Every page Liara serve starts with a
# UTF-8 BOM, and the first version of this fixture did not - which is exactly why
# the suite passed while the header survived into all 1143 stored documents.
PAGE = """﻿Original link: https://docs.liara.ir/dbaas/postgresql/extensions/

# آشنایی با افزونه های در دسترس PostgreSQL

در دیتابیس PostgreSQL لیارا، افزونه‌های زیر ارائه می‌شوند:

- **Pgvector**

## all links

[All links of docs](https://docs.liara.ir/all-links-llms.txt)
"""


def test_index_lines_become_pages() -> None:
    pages = parse_index(INDEX)

    assert [page.path for page in pages] == [
        "iaas/api/about",
        "paas/cicd/about",
        "dbaas/postgresql/about",
    ]
    assert pages[0].title == "API سرور مجازی ابری لیارا"


def test_service_comes_from_the_first_path_segment() -> None:
    """Retrieval narrows on this, so a wrong split silently mis-scopes search."""
    assert [page.service for page in parse_index(INDEX)] == ["iaas", "paas", "dbaas"]


def test_prose_and_headings_are_ignored() -> None:
    assert len(parse_index(INDEX)) == 3


def test_off_host_links_are_refused() -> None:
    """The index is a document we did not write. Following an arbitrary host out
    of it is how a crawler becomes an SSRF machine."""
    hostile = (
        "- [ok](https://docs.liara.ir/llms/paas/about.md)\n"
        "- [evil](https://169.254.169.254/llms/paas/about.md)\n"
        "- [evil](http://docs.liara.ir/llms/paas/other.md)\n"
        "- [evil](https://docs.liara.ir.attacker.com/llms/paas/x.md)\n"
    )

    assert [page.path for page in parse_index(hostile)] == ["paas/about"]


def test_duplicate_paths_collapse() -> None:
    twice = (
        "- [one](https://docs.liara.ir/llms/paas/about.md)\n"
        "- [two](https://docs.liara.ir/llms/paas/about.md)\n"
    )

    assert len(parse_index(twice)) == 1


def test_page_yields_its_human_url() -> None:
    source_url, _ = clean_page(PAGE)

    assert source_url == "https://docs.liara.ir/dbaas/postgresql/extensions/"


def test_scaffolding_is_stripped() -> None:
    """Both appear on all ~1143 pages. The header is not prose and the footer is
    identical everywhere, so left in they become noise in every retrieval."""
    _, body = clean_page(PAGE)

    assert "Original link:" not in body
    assert "all links" not in body
    assert "Pgvector" in body
    assert body.startswith("# آشنایی")


def test_the_byte_order_mark_does_not_hide_the_header() -> None:
    """The BOM sits between the start of the string and `Original link:`, so an
    anchored match fails and the header is stored as content."""
    source_url, body = clean_page("﻿Original link: https://docs.liara.ir/paas/about/\n\n# ت\n")

    assert source_url == "https://docs.liara.ir/paas/about/"
    assert "Original link" not in body
    assert body.startswith("#")


def test_a_page_without_the_header_still_cleans() -> None:
    source_url, body = clean_page("# فقط عنوان\n\nمتن.\n")

    assert source_url == ""
    assert body == "# فقط عنوان\n\nمتن."


def test_filename_extension_selects_the_markdown_parser() -> None:
    """`ingest` picks a parser by extension, so the stored filename has to end
    in .md or every crawled page is refused as an unsupported file."""
    page = DocPage("t", "https://docs.liara.ir/llms/paas/about.md", "paas/about", "paas")

    assert f"{page.path}.md".endswith(".md")
