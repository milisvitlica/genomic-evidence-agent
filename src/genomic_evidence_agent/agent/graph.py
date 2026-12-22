"""Compile the evidence agent as a LangGraph graph.

The graph has four tools: two local dataset queries, plus PubMed search and
article details from the stdio MCP server.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.state import CompiledStateGraph

from genomic_evidence_agent.agent.prompts import SYSTEM_PROMPT
from genomic_evidence_agent.config import Settings, get_settings
from genomic_evidence_agent.mcp.pubmed_server import PubmedMcp, connect_pubmed_mcp
from genomic_evidence_agent.tools.classifier import ClassifierCatalog, build_classifier_tools

logger = logging.getLogger(__name__)


@dataclass
class EvidenceAgent:
    """The running agent: the compiled graph plus the tables, tool names, and PubMed connection it uses."""
    graph: CompiledStateGraph
    catalog: ClassifierCatalog
    tool_names: list[str]
    pubmed_error: str | None
    model: str
    pubmed_mcp: PubmedMcp | None = None

    async def aclose(self) -> None:
        """Stop the PubMed stdio process, if this agent started one."""
        if self.pubmed_mcp is not None:
            await self.pubmed_mcp.aclose()
            self.pubmed_mcp = None


# Claude Sonnet 5.5 can decline a request on safety grounds (stop_reason "refusal").
# With this beta and fallbacks="default", the API reruns a declined request on a
# fallback model chosen by the refusal category, inside the same call.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def chat_model(settings: Settings) -> Any:
    """The model ``create_agent`` runs: a ``ChatAnthropic`` for ``anthropic:`` models, else the string.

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


async def build_evidence_agent(settings: Settings | None = None) -> EvidenceAgent:
    """Attach the two classifier queries and, when enabled, the PubMed MCP tools."""
    from langchain.agents import create_agent

    settings = settings or get_settings()
    catalog = ClassifierCatalog(settings.joined_dataset, settings.scored_vus)
    tools = build_classifier_tools(catalog)
    pubmed_error: str | None = None
    pubmed_mcp: PubmedMcp | None = None
    if settings.pubmed_mcp_enabled:
        try:
            pubmed_mcp = await connect_pubmed_mcp(settings)
            tools.extend(pubmed_mcp.tools)
        except Exception as exc:
            pubmed_error = f"{type(exc).__name__}: {exc}"
            logger.warning("PubMed MCP tools were not loaded: %s", pubmed_error)

    try:
        graph = create_agent(
            chat_model(settings),
            tools=tools,
            system_prompt=SYSTEM_PROMPT,
            checkpointer=MemorySaver(),
        )
    except Exception:
        if pubmed_mcp is not None:
            await pubmed_mcp.aclose()
        raise
    return EvidenceAgent(
        graph=graph,
        catalog=catalog,
        tool_names=[tool.name for tool in tools],
        pubmed_error=pubmed_error,
        model=settings.model,
        pubmed_mcp=pubmed_mcp,
    )
