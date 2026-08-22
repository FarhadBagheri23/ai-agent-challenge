"""Does the agent answer well, or just retrieve well?

`eval_retrieval.py` scores whether the right page comes back. This scores what
the model does with it, which is where the marks actually are:

  grounded    every URL it cites was really retrieved - no invented links
  cited       an answerable question produced at least one citation
  refused     an unanswerable question was refused instead of guessed at
  persian     a Persian question got a Persian answer

    PYTHONPATH=. uv run python scripts/eval_answers.py
    PYTHONPATH=. uv run python scripts/eval_answers.py --limit 6   # quick pass

Runs the real ReAct loop with the real tool registry, so it exercises the system
prompt, the retriever, the grounding gate and the budgets exactly as a user
would. No LLM judge: every check here is mechanical, so the number cannot drift
with the mood of a grader model.
"""

import argparse
import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent import executor
from app.agent.agent import Principal, build_registry
from app.core.config import get_settings
from app.ingestion.liara import DOCS_TENANT
from app.llm.client import LLMClient
from app.llm.embeddings import Embedder

GOLD = Path(__file__).parent / "eval_questions.json"

# Reads the shared crawl and owns nothing, which is what a real user asking
# about Liara's documentation sees.
EVAL_PRINCIPAL = Principal(id="eval", tenant_id=DOCS_TENANT, scopes=frozenset({"documents:read"}))

MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
BARE_URL = re.compile(r"https?://[^\s)\]]+")
PERSIAN = re.compile(r"[؀-ۿ]")

# Retrieval only ever hands back docs.liara.ir pages, so only those can be
# checked against what was retrieved. An earlier version compared every link in
# the answer and counted `https://console.liara.ir` - the real console, which
# the docs themselves tell users to open - as an invented citation. Links off
# this host are counted and listed separately instead of being scored as
# hallucinations or quietly dropped.
DOCS_HOST = "docs.liara.ir"

# An explicit statement that the documentation does not cover it. Deliberately
# narrow: «مستندات» alone was in the old hint list and appears in nearly every
# answer, refusal or not. The false-refusal line below is what keeps this list
# honest - widen it carelessly and answerable questions start reading as
# refusals, which shows up immediately.
REFUSALS = (
    "ندارد",
    "ندارند",
    "ذکر نشده",
    "اشاره نشده",
    "اشاره‌ای نشده",
    "یافت نشد",
    "پیدا نشد",
    "پیدا نکردم",
    "وجود ندارد",
    "موجود نیست",
    "پوشش نمی‌دهد",
    "نمی‌دهند",
    "not documented",
    "not covered",
    "does not cover",
    "no information",
    "could not find",
    "couldn't find",
    "no mention",
)

# Not in Liara's documentation, and phrased like things that are. Taken from
# scripts/check_grounding.py, where they are what proved cosine distance cannot
# gate grounding - so if these are refused, it is the prompt doing the work.
UNANSWERABLE = [
    "چطور در لیارا یک خوشه Kubernetes با ArgoCD راه بیندازم؟",
    "چطور روی لیارا یک قرارداد هوشمند سولیدیتی دیپلوی کنم؟",
    "شماره تماس مدیرعامل لیارا چیست؟",
    "how do I request a refund for my AWS bill?",
]


@dataclass
class Result:
    question: str
    answerable: bool
    answer: str
    retrieved_urls: set[str]
    cited_urls: set[str]  # docs.liara.ir only - see DOCS_HOST
    other_urls: set[str]  # every other link the answer offered
    searched: bool
    error: str = ""

    @property
    def failed(self) -> bool:
        """The run did not produce an answer, so there is no behaviour to score.

        AvalAI stalls on roughly one call in twelve and the loop has a 120s
        budget, so some runs end with no text at all. Counting those as "the
        model declined to refuse" turns a gateway outage into a quality metric -
        they are excluded from every rate and reported on their own line.
        """
        return bool(self.error) or not self.answer.strip()

    @property
    def grounded(self) -> bool:
        """No citation may point somewhere retrieval never returned. This is the
        hallucination check that matters: an invented but plausible docs URL is
        the most expensive thing this product can do."""
        return self.cited_urls <= self.retrieved_urls

    @property
    def refused(self) -> bool:
        """Says outright that the docs do not cover it.

        Citations are not disqualifying. The previous version required zero of
        them, and so scored the Solidity case - the one `check_grounding.py`
        proved no distance threshold can catch - as a failure, for answering
        «مستندات لیارایی که بررسی کردم ... ندارند» while linking the pages it had
        checked. Refusing and showing your work is the behaviour we want, not a
        worse version of refusing.
        """
        return any(phrase in self.answer for phrase in REFUSALS)


async def ask(llm: LLMClient, embedder: Embedder, factory, question: str, answerable: bool):  # type: ignore[no-untyped-def]  # factory is async_sessionmaker; kept off the signature so the script reads as a script
    async with factory() as session:
        # The same Principal type the API builds, not a bare tenant string. The
        # eval passing one thing while `get_principal` returned another is
        # precisely how a broken tenant survived a full scored run.
        registry = build_registry(session, embedder, EVAL_PRINCIPAL, get_settings())
        spoken: list[str] = []
        retrieved: set[str] = set()
        searched = False
        error = ""
        async for event in executor.run(
            llm,
            registry,
            [{"role": "user", "content": question}],
            run_id=str(uuid4()),
            principal="eval",
            scopes=frozenset({"documents:read"}),
        ):
            if event.type == "token":
                spoken.append(event.text)
            elif event.type == "error":
                error = event.code
            elif event.type == "tool_result" and event.tool == "search_documents":
                searched = True
                # The urls the model was actually shown, straight off the block
                # it received - not re-derived, or this would not be a check.
                retrieved |= set(re.findall(r'url="([^"]+)"', event.result))
        answer = "".join(spoken)
    linked = set(MARKDOWN_LINK.findall(answer)) | set(BARE_URL.findall(answer))
    cited = {u for u in linked if DOCS_HOST in u}
    return Result(question, answerable, answer, retrieved, cited, linked - cited, searched, error)


async def main(limit: int) -> None:
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    llm, embedder = LLMClient(settings, settings.llm_model), Embedder(settings)

    answerable = [q["question"] for q in json.loads(GOLD.read_text(encoding="utf-8"))][:limit]
    cases = [(q, True) for q in answerable] + [(q, False) for q in UNANSWERABLE]

    results: list[Result] = []
    for question, is_answerable in cases:
        try:
            results.append(await ask(llm, embedder, factory, question, is_answerable))
        except Exception as exc:
            print(f"  FAILED {question[:44]}: {type(exc).__name__} {exc}")
        print(".", end="", flush=True)
    print()

    broken = [r for r in results if r.failed]
    real = [r for r in results if r.answerable and not r.failed]
    fake = [r for r in results if not r.answerable and not r.failed]

    def pct(n: int, d: int) -> str:
        return f"{n / d:6.1%}" if d else "   n/a"

    if broken:
        codes = sorted({r.error or "empty answer" for r in broken})
        print(f"\n{len(broken)}/{len(results)} runs produced no answer ({', '.join(codes)}).")
        print("Excluded from the rates below - that is gateway health, not answer quality.")

    print(f"\n{len(real)} answerable, {len(fake)} unanswerable\n")
    persian = sum(bool(PERSIAN.search(r.answer)) for r in real)
    print(f"  searched the docs        {pct(sum(r.searched for r in real), len(real))}")
    print(f"  produced a citation      {pct(sum(bool(r.cited_urls) for r in real), len(real))}")
    grounded = sum(r.grounded for r in real)  # the hallucination check
    print(f"  every citation real      {pct(grounded, len(real))}")
    print(f"  answered in Persian      {pct(persian, len(real))}")
    print(f"  refused the unanswerable {pct(sum(r.refused for r in fake), len(fake))}")
    # The counterweight to REFUSALS: an over-broad phrase list shows up here as
    # answerable questions reading like refusals, so the number above cannot be
    # improved by loosening the list.
    print(f"  refused an answerable    {pct(sum(r.refused for r in real), len(real))}  <- want 0")

    for r in real:
        if not r.grounded:
            print(f"\nINVENTED CITATION: {r.question[:56]}")
            for url in sorted(r.cited_urls - r.retrieved_urls):
                print(f"    cited but never retrieved: {url}")
    off_host = {u for r in results for u in r.other_urls}
    if off_host:
        print(f"\nLinked off {DOCS_HOST} (not scored, check these are real):")
        for url in sorted(off_host):
            print(f"    {url}")
    for r in fake:
        if not r.refused:
            print(f"\nDID NOT REFUSE: {r.question[:56]}\n    {r.answer[:400]}")
    for r in real:
        if r.refused:
            print(f"\nREFUSED AN ANSWERABLE ONE: {r.question[:56]}\n    {r.answer[:400]}")

    await engine.dispose()


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--limit", type=int, default=12, help="how many answerable questions")
asyncio.run(main(parser.parse_args().limit))
