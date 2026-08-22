from html import escape

from pydantic import BaseModel, Field

from app.tools.base import Tool


class TicketArgs(BaseModel):
    summary: str = Field(
        min_length=10,
        max_length=1000,
        description="What the user is trying to do and what is going wrong, in their language.",
    )
    stack: str = Field(
        default="",
        max_length=200,
        description="Platform, runtime and versions, if the conversation revealed them.",
    )
    docs_checked: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="Titles of the documentation pages you already searched and ruled out.",
    )


def format_ticket(args: TicketArgs, support_url: str) -> str:
    """The draft the user sends to support, and nothing more.

    Everything here is escaped: `summary` is the user's own words relayed back
    through the model, so it reaches the frontend as untrusted text like any
    retrieved chunk does.
    """
    checked = "\n".join(f"- {escape(title)}" for title in args.docs_checked)
    return (
        "<ticket_draft>\n"
        f"summary: {escape(args.summary)}\n"
        f"stack: {escape(args.stack) or 'not stated'}\n"
        "docs already checked:\n"
        f"{checked or '- none'}\n"
        f"support: {support_url}\n"
        "</ticket_draft>\n"
        "Show this draft to the user, tell them it is ready to send to Liara"
        f" support at {support_url}, and do not attempt the answer again."
    )


def make_ticket_opener(support_url: str) -> Tool:
    async def open_ticket(args: TicketArgs) -> str:
        return format_ticket(args, support_url)

    return Tool(
        name="open_ticket",
        description=(
            "Draft a support ticket for the user when the documentation does not"
            " contain the answer. Say what they asked, what stack they are on and"
            " which pages you already checked, so support does not ask again."
            " Only after searching. Never as a substitute for reading the docs."
        ),
        args=TicketArgs,
        handler=open_ticket,
        scopes=frozenset({"documents:read"}),
        # Nothing is sent yet, but a ticket is the user's words going to their
        # provider under their name. They see the draft and click yes.
        requires_confirmation=True,
    )
