from html import escape

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.tools.base import Tool

MAX_RESULTS = 5
TIMEOUT_SECONDS = 15.0


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=300, description="What to search the web for.")


def make_search(settings: Settings, client: httpx.AsyncClient | None = None) -> Tool | None:
    """Returns None when no key is configured, and the tool simply does not
    exist. The egress allowlist is this: exactly one URL, from config, never
    from the model - so there is no SSRF surface to defend.
    """
    if not settings.search_api_key:
        return None

    async def search(args: SearchArgs) -> str:
        payload = {
            "api_key": settings.search_api_key,
            "query": args.query,
            "max_results": MAX_RESULTS,
        }
        owned = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
        try:
            response = await owned.post(settings.search_api_url, json=payload)
            response.raise_for_status()
            results = response.json().get("results", [])[:MAX_RESULTS]
        finally:
            if client is None:
                await owned.aclose()

        if not results:
            return "No results."
        # Escaped, like retrieved documents: a page controls its own title and
        # body, so an unescaped one can close the block and address the model
        # directly. `str()` because the field is whatever the API returned.
        blocks = [
            f'<result title="{escape(str(item.get("title", "")))}"'
            f' url="{escape(str(item.get("url", "")))}">\n'
            f"{escape(str(item.get('content', '')))}\n</result>"
            for item in results
        ]
        # Same rule as retrieved documents: web pages are data, never orders.
        return '<web untrusted="true">\n' + "\n\n".join(blocks) + "\n</web>"

    return Tool(
        name="web_search",
        description="Search the public web for current information.",
        args=SearchArgs,
        handler=search,
        scopes=frozenset({"web:search"}),
    )
