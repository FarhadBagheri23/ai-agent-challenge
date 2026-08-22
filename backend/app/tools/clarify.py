from pydantic import BaseModel, Field

from app.tools.base import Tool


class ClarifyArgs(BaseModel):
    question: str = Field(
        min_length=1,
        max_length=300,
        description="The one thing you need to know, in the user's own language.",
    )
    options: list[str] = Field(
        min_length=2,
        max_length=6,
        description="The concrete choices, short enough to fit on a button.",
    )


async def _ask(args: ClarifyArgs) -> str:
    """There is nothing to do here. Asking *is* the effect.

    The question and the options already reached the client on the
    `tool_start` event, which is what the chips are rendered from, so this
    handler only has to stop the model from answering its own question.
    """
    return (
        "The question was put to the user and they have not replied yet."
        " Do not guess and do not answer. Say in one short sentence that you"
        " are waiting for their choice, then stop."
    )


def make_clarifier() -> Tool:
    return Tool(
        name="ask_clarification",
        description=(
            "Ask the user one question when the answer genuinely depends on"
            " something they have not said - which platform they deploy, which"
            " database engine, which plan. Give the choices as options."
            " Prefer this over answering for a stack they may not be using."
            " Use it at most once per question."
        ),
        args=ClarifyArgs,
        handler=_ask,
        scopes=frozenset({"documents:read"}),
    )
