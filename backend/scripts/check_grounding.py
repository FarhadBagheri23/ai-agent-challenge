"""Where does the grounding threshold actually go?

`settings.grounding_max_distance` decides when the agent stops answering and
offers a ticket instead. Guessing it is how you either refuse real questions or
keep every hallucination you were trying to stop, so this prints the dense cosine
distance of the best hit for two sets of questions - ones the Liara docs do
answer, and ones they demonstrably do not - and reports the gap between them.

Pick a number inside that gap. If there is no gap, the distance is not a usable
signal on this corpus and the gate needs a different one; say so rather than
picking a number anyway.

    PYTHONPATH=. uv run python scripts/check_grounding.py

Needs a live Postgres with the docs ingested, and a working embedding endpoint.
"""

import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.models import SHARED
from app.db.vector_store import hybrid_search
from app.ingestion.liara import DOCS_TENANT
from app.llm.embeddings import Embedder

# Real questions whose answers are in the docs. Phrased the way a user asks,
# not the way the page is written.
ANSWERABLE = [
    "چطور یک اپلیکیشن Node.js را روی لیارا دیپلوی کنم؟",
    "فایل liara.json چه کاربردی دارد؟",
    "چطور به دیتابیس PostgreSQL وصل شوم؟",
    "خطای ENOENT هنگام دیپلوی یعنی چه؟",
    "چطور دامنه اختصاصی به برنامه‌ام وصل کنم؟",
    "Agent در سرویس هوش مصنوعی لیارا چیست؟",
    "how do I deploy a Django app on Liara?",
]

# Plausible, on-topic-sounding, and not in Liara's documentation. These are what
# the gate exists to catch: retrieval will return its five best pages for every
# one of them, and all five will be wrong.
UNANSWERABLE = [
    "قیمت سهام لیارا در بورس چند است؟",
    "چطور در لیارا یک خوشه Kubernetes با ArgoCD راه بیندازم؟",
    "شماره تماس مدیرعامل لیارا چیست؟",
    "چطور روی لیارا یک قرارداد هوشمند سولیدیتی دیپلوی کنم؟",
    "what is the weather in Tehran tomorrow?",
    "how do I request a refund for my AWS bill?",
]


async def best_distance(session, embedder: Embedder, question: str) -> float | None:  # type: ignore[no-untyped-def]  # AsyncSession, kept off the signature so the script reads as a script
    chunks = await hybrid_search(
        session,
        tenant_id=DOCS_TENANT,
        owner_id=SHARED,  # the crawled corpus, which is what this measures
        query=question,
        embedding=await embedder.embed_one(question),
        candidates=30,
        top_k=5,
    )
    distances = [chunk.distance for chunk in chunks if chunk.distance is not None]
    return min(distances) if distances else None


async def main() -> None:
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    embedder = Embedder(settings)

    async with factory() as session:
        answerable = {q: await best_distance(session, embedder, q) for q in ANSWERABLE}
        unanswerable = {q: await best_distance(session, embedder, q) for q in UNANSWERABLE}

    print("ANSWERABLE — these must stay under the threshold")
    for question, distance in answerable.items():
        print(f"  {distance if distance is None else f'{distance:.4f}'}  {question}")

    print("\nUNANSWERABLE — these must land above it")
    for question, distance in unanswerable.items():
        print(f"  {distance if distance is None else f'{distance:.4f}'}  {question}")

    hits = [d for d in answerable.values() if d is not None]
    misses = [d for d in unanswerable.values() if d is not None]
    if not hits or not misses:
        print("\nnot enough dense results to judge — is the corpus ingested?")
        return

    worst_hit, best_miss = max(hits), min(misses)
    print(f"\nworst answerable {worst_hit:.4f}  vs  closest unanswerable {best_miss:.4f}")
    if worst_hit < best_miss:
        print(f"separated. put grounding_max_distance in ({worst_hit:.4f}, {best_miss:.4f})")
        print(f"suggested: {(worst_hit + best_miss) / 2:.3f}")
    else:
        print("OVERLAP — cosine distance does not separate these two sets.")
        print("Do not pick a threshold from this. The gate needs a different signal.")

    await engine.dispose()


asyncio.run(main())
