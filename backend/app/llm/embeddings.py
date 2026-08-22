import logging
from collections.abc import Sequence

from openai import APIError, AsyncOpenAI

from app.core.config import Settings
from app.llm.client import LLMError

logger = logging.getLogger(__name__)

# The provider caps how much goes in one request; batching is also most of the
# speed. 96 is comfortably under every gateway's limit.
BATCH_SIZE = 96


class Embedder:
    def __init__(self, settings: Settings) -> None:
        self._client = AsyncOpenAI(
            api_key=settings.embedding_api_key or settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=settings.embedding_timeout_seconds,
            # `llm_max_retries`, not a hardcoded 2. This was the setting's whole
            # purpose and the embedder ignored it: a whole-site crawl meets the
            # rate limit whatever the concurrency, and measured at 8 documents
            # in parallel the gateway returned 429 five hundred times and gave
            # up on 48 pages. The SDK honours Retry-After, so more retries is
            # what paces the crawl - lowering concurrency only makes it slower.
            max_retries=settings.llm_max_retries,
        )
        self._model = settings.embedding_model
        self._dimensions = settings.embedding_dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = list(texts[start : start + BATCH_SIZE])
            try:
                # `dimensions` is what makes a 3072-dim model fit a 768-dim
                # column (Matryoshka truncation). Gateways are allowed to ignore
                # it silently, which is why the width check below still runs.
                response = await self._client.embeddings.create(
                    model=self._model, input=batch, dimensions=self._dimensions
                )
            except APIError as exc:
                logger.exception("embedding request failed")
                raise LLMError from exc
            vectors += [item.embedding for item in response.data]

        wrong = next((v for v in vectors if len(v) != self._dimensions), None)
        if wrong is not None:
            # Catch a model/column mismatch here, not as a Postgres error halfway
            # through a 500-chunk ingest.
            raise LLMError(
                f"model returned {len(wrong)}-dim vectors, column expects {self._dimensions}"
            )
        return vectors

    async def embed_one(self, text: str) -> list[float]:
        return (await self.embed([text]))[0]
