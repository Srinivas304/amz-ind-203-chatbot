"""
MCP Research Service — LangGraph Edition  (Project 12)

Identical agent loop to research_digest_service.py (Project 10) — the same
agentic batched-search flow, the same SSE event format, the same synthesis
prompt, the same LLM streaming.

Refactored to use LangGraph for explicit state management and conditional
node routing. The two tool calls (`search_arxiv`, `score_evidence`) are
dispatched over the MCP stdio protocol to the arxiv_tools_server.

API contract with frontend remains unchanged — same SSE events, same structure.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
from collections.abc import AsyncGenerator, Callable
from datetime import datetime
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import START, END, StateGraph
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import OpenAIError

from ..ai.llm import llm
from ..schemas.research_digest import ResearchDigestRequest

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LangGraph State Definition
# ---------------------------------------------------------------------------


class ResearchState(TypedDict):
    """State container for the research digest workflow."""

    # Request inputs
    topic: str
    objective: str | None
    max_papers: int
    max_batches: int
    user_email: str

    # Search state
    batch_index: int
    collected: list[dict]
    seen_ids: set[str]
    batch_size: int

    # Evidence evaluation
    sufficiency: dict[str, Any]
    should_continue_searching: bool

    # Synthesis state
    sections_output: list[dict[str, str]]
    section_order: list[str]

    # Error handling
    error_message: str | None

    # SSE event callback
    emit_event: Callable[[str, dict[str, Any]], None]
    mcp_session: ClientSession | None

# ---------------------------------------------------------------------------
# Path to the MCP server entry-point (same repo, backend/mcp_server/)
# ---------------------------------------------------------------------------

_MCP_SERVER_SCRIPT = str(
    Path(__file__).resolve().parent.parent.parent / "mcp_server" / "arxiv_tools_server.py"
)

_SERVER_PARAMS = StdioServerParameters(
    command=sys.executable,
    args=[_MCP_SERVER_SCRIPT],
    env=None,
)

# ---------------------------------------------------------------------------
# Digest sections — identical to research_digest_service.py
# ---------------------------------------------------------------------------

_SECTIONS: list[tuple[str, str]] = [
    (
        "Executive Summary",
        "Write a concise executive summary for engineering leaders. Include the current state, momentum, and why this topic matters now.",
    ),
    (
        "Key Findings",
        "Produce 5-8 bullet findings with short evidence citations in the form [Paper #]. Focus on concrete, non-generic findings.",
    ),
    (
        "Methodology Landscape",
        "Summarize the main methods and architectures used across the papers. Group similar approaches.",
    ),
    (
        "Consensus And Disagreements",
        "Describe where papers agree and where outcomes conflict. Explain possible reasons for disagreement.",
    ),
    (
        "Research Gaps",
        "List unresolved problems, missing evaluations, and data limitations that appear repeatedly.",
    ),
    (
        "Practical Recommendations",
        "Give practical next steps for a product or engineering team, grounded in the evidence above.",
    ),
]

# ---------------------------------------------------------------------------
# SSE helpers
# ---------------------------------------------------------------------------


def _sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=True)}\n\n"


def _build_paper_context(papers: list[dict], objective: str | None) -> str:
    objective_line = f"Digest objective: {objective.strip()}\n\n" if objective and objective.strip() else ""
    lines = [objective_line, "Evidence papers:"]

    for index, paper in enumerate(papers, start=1):
        summary = paper.get("summary", "")[:900]
        authors_list: list[str] = paper.get("authors", [])
        authors = ", ".join(authors_list[:6]) if authors_list else "Unknown"
        cats_list: list[str] = paper.get("categories", [])
        categories = ", ".join(cats_list[:5]) if cats_list else "Unspecified"
        lines.append(
            f"Paper #{index}\n"
            f"Title: {paper.get('title', '')}\n"
            f"arXiv: {paper.get('arxiv_id', '')}\n"
            f"Published: {paper.get('published', '')}\n"
            f"Authors: {authors}\n"
            f"Categories: {categories}\n"
            f"Relevance: {paper.get('relevance_score', 0)}\n"
            f"Summary: {summary}\n"
            f"URL: {paper.get('url', '')}\n"
        )

    return "\n".join(lines).strip()


def _extract_tool_text(result: Any) -> str:
    """Extract textual payload from an MCP CallToolResult.

    MCP responses can include multiple content blocks, and the first block is
    not guaranteed to contain the JSON payload.
    """
    parts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text_value = getattr(item, "text", None)
        if isinstance(text_value, str) and text_value.strip():
            parts.append(text_value.strip())

    return "\n".join(parts).strip()


def _parse_json_payload(raw: str) -> Any:
    """Parse JSON from plain text, optionally wrapped in markdown fences."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("MCP tool returned empty content")

    # FastMCP returns tool execution errors as plain text blocks.
    if cleaned.lower().startswith("error executing tool"):
        raise ValueError(cleaned)

    # Support fenced payloads like ```json ... ```.
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Try extracting the first JSON object/array from mixed text.
        match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
        if match:
            return json.loads(match.group(1))

    raise ValueError(f"MCP tool returned non-JSON content: {cleaned[:240]}")


def _friendly_mcp_error(exc: Exception) -> str:
    """Convert MCP tool/transport errors into user-facing messages."""
    message = str(exc)
    lower = message.lower()

    if "429" in message or "rate limit" in lower:
        return "arXiv rate limit reached. Please retry in about a minute."

    if "search_arxiv" in lower:
        return f"arXiv request failed: {message}"

    if "score_evidence" in lower:
        return f"Evidence scoring failed: {message}"

    return f"MCP tool execution failed: {message}"


def _is_rate_limit_error(exc: Exception) -> bool:
    message = str(exc)
    lower = message.lower()
    return "429" in message or "rate limit" in lower


# ---------------------------------------------------------------------------
# MCP tool helpers
# ---------------------------------------------------------------------------


async def _call_search_arxiv(
    session: ClientSession,
    topic: str,
    start: int,
    max_results: int,
) -> list[dict]:
    """Call the search_arxiv MCP tool and return parsed papers."""
    result = await session.call_tool(
        "search_arxiv",
        {"topic": topic, "start": start, "max_results": max_results},
    )
    if not getattr(result, "content", None):
        return []
    raw = _extract_tool_text(result)
    parsed = _parse_json_payload(raw)
    if isinstance(parsed, list):
        return parsed
    raise ValueError("search_arxiv returned an unexpected payload shape")


async def _call_score_evidence(
    session: ClientSession,
    papers: list[dict],
    target_max_papers: int,
) -> dict[str, Any]:
    """Call the score_evidence MCP tool and return the sufficiency dict."""
    result = await session.call_tool(
        "score_evidence",
        {
            "papers_json": json.dumps(papers),
            "target_max_papers": target_max_papers,
        },
    )
    if not getattr(result, "content", None):
        return {"sufficient": False, "reason": "MCP tool returned no content."}
    raw = _extract_tool_text(result)
    parsed = _parse_json_payload(raw)
    if isinstance(parsed, dict):
        return parsed
    raise ValueError("score_evidence returned an unexpected payload shape")


# ---------------------------------------------------------------------------
# LangGraph Node Functions
# ---------------------------------------------------------------------------


async def _search_batch_node(state: ResearchState) -> dict[str, Any]:
    """Search one batch of arXiv papers and update collected papers."""
    session = state["mcp_session"]
    if not session:
        raise RuntimeError("MCP session not initialized")

    batch_index = state["batch_index"]
    start = batch_index * state["batch_size"]

    state["emit_event"](
        "progress",
        {
            "stage": "search",
            "message": f"[LG] Searching arXiv batch {batch_index + 1}/{state['max_batches']}...",
            "batch": batch_index + 1,
        },
    )

    # Retry logic for rate limiting
    batch_papers: list[dict] = []
    search_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            batch_papers = await _call_search_arxiv(
                session, topic=state["topic"], start=start, max_results=state["batch_size"]
            )
            search_error = None
            break
        except Exception as tool_exc:
            search_error = tool_exc
            if _is_rate_limit_error(tool_exc) and attempt < 3:
                wait_seconds = attempt * 2
                state["emit_event"](
                    "progress",
                    {
                        "stage": "search",
                        "message": f"arXiv rate-limited, retrying in {wait_seconds}s (attempt {attempt + 1}/3)...",
                    },
                )
                await asyncio.sleep(wait_seconds)
                continue
            break

    if search_error:
        return {
            "error_message": _friendly_mcp_error(search_error),
            "batch_index": batch_index + 1,
        }

    if not batch_papers:
        state["emit_event"](
            "progress", {"stage": "search", "message": "No more arXiv results available."}
        )
        return {"batch_index": state["max_batches"]}  # Force exit loop

    # Deduplicate and add new papers
    new_collected = list(state["collected"])
    for paper in batch_papers:
        arxiv_id = paper.get("arxiv_id", "")
        if arxiv_id and arxiv_id not in state["seen_ids"]:
            state["seen_ids"].add(arxiv_id)
            new_collected.append(paper)

    # Sort and trim
    new_collected.sort(
        key=lambda p: (p.get("relevance_score", 0), p.get("published", "")),
        reverse=True,
    )
    new_collected = new_collected[: max(state["max_papers"] * 2, state["max_papers"])]

    return {
        "collected": new_collected,
        "batch_index": batch_index + 1,
    }


async def _evaluate_evidence_node(state: ResearchState) -> dict[str, Any]:
    """Evaluate collected papers using MCP score_evidence tool."""
    session = state["mcp_session"]
    if not session:
        raise RuntimeError("MCP session not initialized")

    try:
        sufficiency = await _call_score_evidence(session, state["collected"], state["max_papers"])
    except Exception as tool_exc:
        return {"error_message": _friendly_mcp_error(tool_exc)}

    state["emit_event"](
        "evidence",
        {"summary": sufficiency, "sample_size": len(state["collected"])},
    )

    # Determine if we should continue searching
    should_continue = (
        not sufficiency.get("sufficient", False)
        and len(state["collected"]) < state["max_papers"]
        and state["batch_index"] < state["max_batches"]
    )

    return {
        "sufficiency": sufficiency,
        "should_continue_searching": should_continue,
    }


def _router_continue_or_synthesize(state: ResearchState) -> str:
    """Route to continue searching or move to synthesis."""
    if state.get("error_message"):
        return "error"
    if state["should_continue_searching"]:
        return "search"
    return "synthesize"


async def _synthesize_node(state: ResearchState) -> dict[str, Any]:
    """Generate structured digest sections via LLM streaming."""
    selected = state["collected"][: state["max_papers"]]

    if not selected:
        return {"error_message": "No arXiv papers were found for this topic. Try broader keywords."}

    state["emit_event"](
        "papers",
        {
            "papers": selected,
            "summary": state["sufficiency"],
        },
    )

    context_block = _build_paper_context(selected, state["objective"])
    state["emit_event"](
        "progress", {"stage": "synthesis", "message": "Generating structured digest sections..."}
    )

    sections_output: list[dict[str, str]] = []
    section_order: list[str] = []

    for section_title, section_instruction in _SECTIONS:
        state["emit_event"]("section_start", {"section": section_title})
        section_order.append(section_title)

        section_prompt = (
            "You are a rigorous research analyst.\n"
            "Write only markdown content for the requested section title.\n"
            "Use evidence citations like [Paper #3] in key claims.\n"
            "Avoid generic statements and avoid repeating prior sections.\n\n"
            f"Topic: {state['topic']}\n"
            f"Section title: {section_title}\n"
            f"Section task: {section_instruction}\n\n"
            f"{context_block}"
        )

        section_text_parts: list[str] = []
        async for token in llm.astream(
            [
                SystemMessage(
                    content="You produce concise, evidence-grounded research digest sections in markdown."
                ),
                HumanMessage(content=section_prompt),
            ],
            config={"metadata": {"user_email": state["user_email"]}},
        ):
            chunk = getattr(token, "content", str(token))
            if not chunk:
                continue
            section_text_parts.append(chunk)
            state["emit_event"](
                "section_chunk", {"section": section_title, "chunk": chunk}
            )

        section_text = "".join(section_text_parts).strip()
        sections_output.append({"section": section_title, "content": section_text})
        state["emit_event"]("section_end", {"section": section_title})

    state["emit_event"](
        "complete",
        {
            "topic": state["topic"],
            "objective": state["objective"],
            "generated_at": datetime.utcnow().isoformat() + "Z",
            "evidence": state["sufficiency"],
            "paper_count": len(selected),
            "sections": sections_output,
        },
    )

    return {"sections_output": sections_output, "section_order": section_order}


# ---------------------------------------------------------------------------
# Main streaming generator
# ---------------------------------------------------------------------------


async def stream_mcp_research_digest(
    request: ResearchDigestRequest,
    user_email: str,
) -> AsyncGenerator[str, None]:
    """Streaming generator with LangGraph orchestration.

    Nodes are connected via conditional routing:
      search → evaluate → (continue_or_synthesize router) → search OR synthesize

    SSE events flow through a callback mechanism.
    """
    topic = request.topic.strip()
    objective = (request.objective or "").strip() or None
    batch_size = 10

    # Event queue for SSE streaming
    event_queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

    def emit_event(event_type: str, payload: dict[str, Any]) -> None:
        """Callback for nodes to emit SSE events."""
        try:
            event_queue.put_nowait((event_type, payload))
        except asyncio.QueueFull:
            logger.warning(f"Event queue full, dropping event: {event_type}")

    initial_sufficiency: dict[str, Any] = {
        "papers_collected": 0,
        "unique_categories": 0,
        "unique_years": 0,
        "average_relevance": 0.0,
        "top_relevance": 0.0,
        "sufficient": False,
        "reason": "No evidence collected yet.",
    }

    try:
        emit_event("progress", {"stage": "start", "message": "Starting LangGraph-powered MCP research digest..."})

        # ===================================================================
        # MCP Session Management
        # ===================================================================

        async with stdio_client(_SERVER_PARAMS) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                # =============================================================
                # Build LangGraph Workflow
                # =============================================================

                graph_builder = StateGraph(ResearchState)

                # Add nodes
                graph_builder.add_node("search", _search_batch_node)
                graph_builder.add_node("evaluate", _evaluate_evidence_node)
                graph_builder.add_node("synthesize", _synthesize_node)

                # Add edges
                graph_builder.add_edge(START, "search")
                graph_builder.add_edge("search", "evaluate")
                graph_builder.add_conditional_edges(
                    "evaluate",
                    _router_continue_or_synthesize,
                    {
                        "search": "search",
                        "synthesize": "synthesize",
                        "error": END,
                    },
                )
                graph_builder.add_edge("synthesize", END)

                graph = graph_builder.compile()

                # =============================================================
                # Initialize State
                # =============================================================

                initial_state: ResearchState = {
                    "topic": topic,
                    "objective": objective,
                    "max_papers": request.max_papers,
                    "max_batches": request.max_batches,
                    "user_email": user_email,
                    "batch_index": 0,
                    "collected": [],
                    "seen_ids": set(),
                    "batch_size": batch_size,
                    "sufficiency": initial_sufficiency,
                    "should_continue_searching": True,
                    "sections_output": [],
                    "section_order": [],
                    "error_message": None,
                    "emit_event": emit_event,
                    "mcp_session": session,
                }

                # =============================================================
                # Run Graph with Event Streaming
                # =============================================================

                async def run_graph() -> ResearchState:
                    """Run the graph and return final state."""
                    final_state = await graph.ainvoke(initial_state)
                    event_queue.put_nowait(None)  # Sentinel for stream completion
                    return final_state

                # Start the graph execution in a task
                graph_task = asyncio.create_task(run_graph())

                # Stream events from the queue
                while True:
                    event_item = await event_queue.get()

                    if event_item is None:
                        # End sentinel
                        break

                    event_type, payload = event_item
                    yield _sse(event_type, payload)

                # Wait for graph to complete and handle any errors
                final_state = await graph_task

                if final_state.get("error_message"):
                    yield _sse("error", {"message": final_state["error_message"]})

                yield "event: done\ndata: \n\n"

    except Exception as exc:
        logger.exception("mcp_research_digest_langgraph_failed")
        if isinstance(exc, OpenAIError):
            yield _sse("error", {"message": f"Digest generation failed: {exc}"})
        else:
            yield _sse("error", {"message": f"Unexpected error: {exc}"})
        yield "event: done\ndata: \n\n"
