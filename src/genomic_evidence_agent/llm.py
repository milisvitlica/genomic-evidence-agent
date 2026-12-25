"""Build the chat model named by ``MODEL``.

Kept outside ``agent/`` so that scripts can use the model without importing the agent
graph and the dataset code.
"""

from __future__ import annotations

from typing import Any

from genomic_evidence_agent.config import Settings


# Claude Sonnet 5.5 can decline a request on safety grounds (stop_reason "refusal").
# With this beta and fallbacks="default", the API reruns a declined request on a
# fallback model chosen by the refusal category, inside the same call.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def chat_model(settings: Settings) -> Any:
    """The model ``create_agent`` runs: a ``ChatAnthropic`` for ``anthropic:`` models, else the string (for other providers).

    LangChain's default ``max_tokens`` for current Claude models is the 128K maximum,
    which the Anthropic SDK refuses on a non-streaming call, so it is set here.
    """
    provider, _, name = settings.model.partition(":")
    if provider != "anthropic":
        return settings.model
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(
        model=name,
        max_tokens=settings.model_max_tokens,
        effort=settings.model_effort,
        betas=[_FALLBACK_BETA],
        model_kwargs={"fallbacks": "default"},
    )
