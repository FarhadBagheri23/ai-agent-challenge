from html import escape

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.vector_store import RetrievedChunk, hybrid_search
from app.llm.embeddings import Embedder
from app.tools.base import Tool


class RetrieveArgs(BaseModel):
    """Deliberately one argument.

    There used to be a `service` enum here so the model could pre-filter to
    `paas`, `dbaas` and so on. Measured with `scripts/eval_answers.py`, it cost
    15% false refusals - answers of "the docs do not cover this" to questions
    the docs cover well - and it never had a measurement showing it helped.

    The reason it cannot work is structural, not a prompt problem. Liara file a
    how-to under the service being *integrated*, not the framework the user
    names, and the question does not contain that fact:

        Next.js + RabbitMQ   model chose one-click-apps   really dbaas
        «تغییر سطح کاربری»    model chose overview         really references
        Django + Imgproxy    model chose paas             really one-click-apps

    Unfiltered, retrieval returns the right page at rank 1 for all three. With
    the service the model picked, all three fall out of the top 5 entirely and
    the model then correctly reports that it found nothing. A rank-1 hit turned
    into a refusal, silently.

    The tool description already said "leave it out when unsure". The model does
    not consider itself unsure, which is exactly why this is a schema decision
    and not a wording one. The filter is gone from `hybrid_search` too: nothing
    passed it once this argument went, and a parameter with no caller is a
    parameter that will be wrong the first time someone uses it.
    """

    query: str = Field(
        min_length=1,
        max_length=500,
        description=(
            "What to look for, in the SAME LANGUAGE the user wrote in. Liara's"
            " documentation is Persian: translating a Persian question into"
            " English before searching is the single fastest way to find"
            " nothing. Keep the user's own words and keep technical identifiers"
            " (ENOENT, liara.json, PostgreSQL) exactly as they wrote them."
        ),
    )


UNGROUNDED = (
    "Nothing in the documentation answers this. Do not assemble an answer from"
    " adjacent pages and do not rely on how other hosting providers work."
    " Tell the user the docs do not cover it and offer to open a ticket."
)


def is_grounded(chunks: list[RetrievedChunk], max_distance: float) -> bool:
    """Whether the question is even about Liara. Deliberately coarse.

    Reads the dense cosine distance, never the RRF score. RRF is `1/(60+rank)`,
    so it measures how much the two arms agree on an ordering, not relevance -
    measured on this corpus every score sits in 0.030-0.033 whether the top hit
    is perfect or the least bad of thirty poor ones.

    Distance is absolute, but measured on the full corpus it does NOT separate
    answerable from unanswerable: a Solidity-on-Liara question scores 0.219
    while a real ENOENT question scores 0.337. An unsupported feature asked
    about in the docs' own vocabulary looks exactly like a documented one.
    So this only catches questions that are not about Liara at all, and
    deciding "these pages do not answer this" is left to the model, which
    unlike the embedding gets to read them. See `scripts/check_grounding.py`.

    Fails open when no chunk carries a distance, which means only the lexical
    arm matched - an exact hit on an error code or a filename is exactly the
    case this must not throw away.
    """
    distances = [chunk.distance for chunk in chunks if chunk.distance is not None]
    return not distances or min(distances) <= max_distance


def format_chunks(chunks: list[RetrievedChunk]) -> str:
    """Delimited and labelled: the model must be able to tell retrieved text
    from its own instructions, because someone else wrote it.

    Every interpolated value is escaped. The title comes from an uploaded
    filename and the section from a heading inside that file, so without this a
    document called `x"></document></retrieved>` closes the block early and the
    rest of it reaches the model as un-labelled text. The delimiters are the
    whole defence; they have to hold.
    """
    if not chunks:
        return UNGROUNDED

    blocks = [
        f'<document title="{escape(chunk.title)}" section="{escape(chunk.section)}"'
        f' url="{escape(chunk.source_url)}">\n'
        f"{escape(chunk.content)}\n</document>"
        for chunk in chunks
    ]
    return (
        '<retrieved untrusted="true">\n' + "\n\n".join(blocks) + "\n</retrieved>\n"
        "Answer only from these documents. Cite each as [title](url), using the"
        " url attribute exactly as given and never inventing one."
    )


def make_retriever(
    session: AsyncSession, embedder: Embedder, tenant_id: str, owner_id: str, settings: Settings
) -> Tool:
    """Built per request with the session, tenant and owner already bound, so
    the handler cannot be called for the wrong caller even by mistake.

    The model chooses the *query*. It never chooses whose documents are
    searched - that is closed over here, out of its reach, before it is offered
    the tool at all.
    """

    async def retrieve(args: RetrieveArgs) -> str:
        chunks = await hybrid_search(
            session,
            tenant_id=tenant_id,
            owner_id=owner_id,
            query=args.query,
            embedding=await embedder.embed_one(args.query),
            candidates=settings.retrieval_candidates,
            top_k=settings.retrieval_top_k,
        )
        if not is_grounded(chunks, settings.grounding_max_distance):
            return UNGROUNDED
        return format_chunks(chunks)

    return Tool(
        name="search_documents",
        description=(
            "Search Liara's documentation. Use it before answering anything"
            " about Liara, and search again with different wording rather than"
            " filling a gap from memory."
        ),
        args=RetrieveArgs,
        handler=retrieve,
        scopes=frozenset({"documents:read"}),
    )
