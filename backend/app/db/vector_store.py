import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import SHARED, TEXT_SEARCH_CONFIG, Chunk

# Reciprocal Rank Fusion constant. 60 is the value from the original paper and
# nobody has ever needed to tune it.
RRF_K = 60


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """What the model is shown, and only that.

    Narrower than the `Chunk` row it comes from: `document_id`, `page`, `service`
    and the RRF `score` were all carried here and read by nothing. A field that
    exists but is never consumed is a field that will be wrong the first time
    someone trusts it.
    """

    id: UUID  # the identity `fuse` de-duplicates on
    title: str
    section: str
    content: str
    source_url: str = ""
    # Cosine distance from the dense arm: 0 is identical, 1 is unrelated. This is
    # an absolute measure of how close the chunk is to the question, which is why
    # the grounding gate reads this and not the RRF score.
    # None when only the lexical arm found this chunk.
    distance: float | None = None


def _cite(chunk: Chunk, distance: float | None) -> RetrievedChunk:
    return RetrievedChunk(
        id=chunk.id,
        title=chunk.title,
        section=chunk.section,
        content=chunk.content,
        source_url=chunk.source_url,
        distance=distance,
    )


def _scope(tenant_id: str, owner_id: str) -> list[ColumnElement[bool]]:
    """Everything that narrows the corpus, as SQL. Both arms use it, so neither
    can forget a filter and neither can fetch-then-filter in Python.

    Two conditions, not one. The tenant picks the corpus; the owner decides
    which rows inside it this caller may see - the shared crawl, plus their own
    uploads and nobody else's. With only the tenant filter, two users of the
    same documentation would retrieve each other's private files.
    """
    return [
        Chunk.tenant_id == tenant_id,
        Chunk.owner_id.in_((SHARED, owner_id)),
    ]


async def _dense(
    session: AsyncSession,
    tenant_id: str,
    embedding: list[float],
    limit: int,
    owner_id: str,
) -> list[tuple[Chunk, float]]:
    """Cosine nearest neighbours over the HNSW index, each with its distance.

    The distance is selected rather than just ordered by, because it is the only
    absolute relevance signal either arm produces and the grounding gate needs it.
    """
    distance = Chunk.embedding.cosine_distance(embedding).label("distance")
    stmt = (
        select(Chunk, distance)
        .where(*_scope(tenant_id, owner_id))  # in the WHERE clause, never post-filtered
        .order_by(distance)
        .limit(limit)
    )
    return [(row.Chunk, row.distance) for row in await session.execute(stmt)]


def any_lexeme(query: str) -> ColumnElement[TSQUERY]:
    """A tsquery matching *any* word of the query, not all of them.

    `websearch_to_tsquery` ANDs every term, which is wrong for a question. A user
    asking «چطور با PGAdmin به دیتابیس وصل شوم؟» makes «چطور» and «شوم» mandatory,
    and no page contains them - measured 1 match in 7 real questions. Postgres
    ships no Persian stopword list, so those words are never dropped for us.

    This arm only has to *generate candidates*; RRF fusion and top_k supply the
    precision, so recall is what matters. Ranking still separates them - an
    off-topic page scores ~0.012 against ~0.05 for a real hit.

    The query is normalised through the same config as the column, then its
    lexemes are OR-ed. All tokenising happens inside Postgres, so no user text is
    ever concatenated into SQL. A query with no lexemes yields an empty tsquery,
    which matches nothing and leaves the dense arm to answer.
    """
    lexemes = func.tsvector_to_array(func.to_tsvector(TEXT_SEARCH_CONFIG, query))
    return func.to_tsquery(TEXT_SEARCH_CONFIG, func.array_to_string(lexemes, " | "))


# A filename (`liara.json`), a SCREAMING_CASE env var (`DATABASE_URL`), a CLI
# flag (`--platform`), or a 4xx/5xx status code. ASCII-only by construction, so
# Persian words can never match.
LITERAL = re.compile(
    r"[A-Za-z_][A-Za-z0-9_-]*\.[a-z]{2,5}|[A-Z][A-Z0-9_]{3,}|--[a-z][a-z-]+|\b[45][0-9]{2}\b"
)


def literal_tokens(query: str) -> str:
    """The exact strings in a query, space separated, or "" if there are none.

    This is what decides whether the lexical arm runs at all, and it is worth
    the regex. Measured over 60 generated Persian questions and 30 exact-string
    lookups (`scripts/eval_retrieval.py`):

    | strategy               | natural language | exact strings |
    |------------------------|------------------|---------------|
    | dense only             | 83.3%            | 63.3%         |
    | lexical only           | 20.0%            | 100%          |
    | hybrid, both arms, all terms | 70.0%      | 86.7%         |
    | **this: routed**       | **83.3%**        | **86.7%**     |

    Running both arms on the whole query was **worse than deleting the lexical
    arm entirely** - 70.0% against 83.3%. `any_lexeme` ORs every term, so the
    words in «چطور برنامه جنگو را روی لیارا دیپلوی کنم؟» that carry no signal -
    «چطور», «برنامه», «دیپلوی» - match every quick-start page in the corpus
    equally, and RRF then promoted Go, Angular and Vue above the Django page
    that the dense arm had found correctly. Worse, «جنگو» can never match
    «Django»: users write framework names in Persian script and the docs write
    them in Latin, so the lexical arm cannot help on those questions anyway.

    But it cannot be deleted either: on exact strings it is the only arm that
    works, 100% against dense's 63.3%. An embedding of `HEADER_X_FORWARDED_HOST`
    is not close to the page that documents it.

    So the arm is kept and fed only the literals. Prose goes to dense alone.
    """
    return " ".join(LITERAL.findall(query))


def lexical_statement(
    tenant_id: str, query: str, limit: int, owner_id: str
) -> Select[tuple[Chunk]]:
    """Postgres full-text. Dense search misses exact strings like error codes.

    The config must be the same one the `search` column was generated with, or
    the query is tokenised differently from the documents and matches nothing.
    Separate from the execution so a test can read the SQL without a database.
    """
    tsquery = any_lexeme(query)
    return (
        select(Chunk)
        .where(*_scope(tenant_id, owner_id), Chunk.search.op("@@")(tsquery))
        .order_by(func.ts_rank(Chunk.search, tsquery).desc())
        .limit(limit)
    )


async def _lexical(
    session: AsyncSession, tenant_id: str, query: str, limit: int, owner_id: str
) -> list[Chunk]:
    return list((await session.scalars(lexical_statement(tenant_id, query, limit, owner_id))).all())


def fuse(
    ranked_lists: list[list[Chunk]],
    top_k: int,
    distances: dict[UUID, float] | None = None,
) -> list[RetrievedChunk]:
    """Reciprocal Rank Fusion: position matters, raw scores from different
    scales do not, so there is nothing to normalise.

    `distances` rides along untouched. Fusing it would be meaningless - it is
    kept precisely because it is *not* a rank.
    """
    scores: dict[UUID, float] = {}
    seen: dict[UUID, Chunk] = {}
    distances = distances or {}

    for ranked in ranked_lists:
        for position, chunk in enumerate(ranked):
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (RRF_K + position + 1)
            seen[chunk.id] = chunk

    best = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:top_k]
    return [_cite(seen[cid], distances.get(cid)) for cid, _ in best]


async def hybrid_search(
    session: AsyncSession,
    *,
    tenant_id: str,
    owner_id: str,
    query: str,
    embedding: list[float],
    candidates: int = 30,
    top_k: int = 5,
) -> list[RetrievedChunk]:
    dense = await _dense(session, tenant_id, embedding, candidates, owner_id)
    # Only the exact strings reach the lexical arm, and only if there are any -
    # see `literal_tokens` for the measurements. Most questions are pure prose,
    # so this also skips a query rather than paying for one that would hurt.
    literals = literal_tokens(query)
    lexical = await _lexical(session, tenant_id, literals, candidates, owner_id) if literals else []
    return fuse(
        [[chunk for chunk, _ in dense], lexical],
        top_k,
        {chunk.id: distance for chunk, distance in dense},
    )
