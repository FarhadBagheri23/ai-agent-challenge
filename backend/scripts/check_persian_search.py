"""Does the lexical arm actually find Persian pages from Persian questions?

The unit tests can only prove the column and the query agree on a config and
that we OR rather than AND. Whether that *finds anything* is a Postgres
behaviour question, so it needs a real Postgres and real text.

    PYTHONPATH=. uv run python scripts/check_persian_search.py

(PYTHONPATH because the app is not installed into the venv as a package; pytest
sets the same thing via its own `pythonpath` setting.)
"""

import asyncio

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.core.config import get_settings
from app.db.models import TEXT_SEARCH_CONFIG
from app.db.vector_store import any_lexeme

# A real paragraph from the Liara docs.
PAGE = (
    "# اتصال به دیتابیس PostgreSQL در PGAdmin\n\n"
    "برای اتصال به دیتابیس PostgreSQL از طریق PGAdmin، ابتدا گزینه نحوه اتصال را "
    "فعال کنید. سپس با نام کاربری root@pgadmin.org وارد شوید. در صورت بروز خطای "
    "ENOENT هنگام خواندن liara.json، مسیر فایل را بررسی کنید."
)

# How people actually ask, not how documents are written.
SHOULD_MATCH = [
    "اتصال به PGAdmin",
    "چطور با PGAdmin به دیتابیس وصل شوم؟",
    "نحوه اتصال به پستگرس",
    "liara.json",
    "ENOENT",
]
SHOULD_NOT_MATCH = [
    "تنظیم رکورد DNS برای دامنه",
    "قیمت سرور مجازی",
]


async def rank(conn: AsyncConnection, body: str, query: str) -> float:
    vector = func.to_tsvector(TEXT_SEARCH_CONFIG, body)
    tsquery = any_lexeme(query)
    matched, score = (
        await conn.execute(select(vector.op("@@")(tsquery), func.ts_rank(vector, tsquery)))
    ).one()
    return float(score) if matched else 0.0


async def main() -> None:
    engine = create_async_engine(get_settings().database_url)
    async with engine.connect() as conn:
        extensions = (
            await conn.execute(text("SELECT extname FROM pg_extension ORDER BY extname"))
        ).scalars()
        print(f"extensions: {', '.join(extensions)}\n")

        hits = {query: await rank(conn, PAGE, query) for query in SHOULD_MATCH}
        misses = {query: await rank(conn, PAGE, query) for query in SHOULD_NOT_MATCH}

        for query, score in hits.items():
            print(f"  {'MATCH ' if score else 'MISS  '} {score:.4f}  {query}")
        print()
        for query, score in misses.items():
            print(f"  {'noise ' if score else 'none  '} {score:.4f}  {query}")

        failed = [query for query, score in hits.items() if not score]
        assert not failed, f"the lexical arm finds nothing for: {failed}"

        # Off-topic pages may match a stray word - that is fine for a candidate
        # generator - but they must rank well below a real hit, or fusion cannot
        # tell them apart.
        worst_hit = min(hits.values())
        loudest_miss = max(misses.values(), default=0.0)
        print(f"\nweakest real hit {worst_hit:.4f} vs loudest off-topic {loudest_miss:.4f}")
        assert worst_hit > loudest_miss, "off-topic text outranks a real match"

    await engine.dispose()
    print("\nOK")


asyncio.run(main())
