"""
MCP Server — ArXiv Research Tools — LangGraph Edition  (Project 12)

Exposes research tools powered by LangGraph for orchestration:

  • search_arxiv   — query the arXiv API and return parsed papers as JSON
  • score_evidence — evaluate whether collected papers are sufficient
  • run_research_workflow — stateful workflow managing batched search & evaluation

The workflow uses LangGraph nodes for search, evaluation, and routing.
State is managed internally per workflow run.

Run via stdio transport (spawned as a subprocess by mcp_research_service.py):
  python -m mcp_server.arxiv_tools_server
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from statistics import mean
from typing import Any, TypedDict
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET

import httpx
from langgraph.graph import START, END, StateGraph
from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# FastMCP application
# ---------------------------------------------------------------------------

mcp = FastMCP("arxiv-research-tools")

# ---------------------------------------------------------------------------
# LangGraph State Definition
# ---------------------------------------------------------------------------


class ResearchWorkflowState(TypedDict):
    """State for the internal research workflow graph."""

    # Request inputs
    topic: str
    start_index: int
    max_results_per_batch: int
    max_batches: int
    target_papers: int

    # Search state
    batch_index: int
    collected_papers: list[dict]
    search_error: str | None

    # Evaluation
    evidence_summary: dict[str, Any]
    should_continue: bool

    # Results
    final_papers: list[dict]
    final_summary: dict[str, Any]
    workflow_error: str | None

# ---------------------------------------------------------------------------
# Internal helpers (mirrors of the private functions in research_digest_service)
# ---------------------------------------------------------------------------

_ARXIV_API_URL = "https://export.arxiv.org/api/query"
_ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom"}
_ARXIV_MAX_RETRIES = 4
_ARXIV_BASE_BACKOFF_SECONDS = 2.0
_ARXIV_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "in", "into", "is", "it", "of", "on", "or", "that", "the", "to", "with",
}


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _extract_keywords(text: str) -> set[str]:
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9-]{2,}", text.lower())
    return {t for t in tokens if t not in _STOPWORDS}


def _relevance_score(topic_keywords: set[str], title: str, summary: str) -> float:
    if not topic_keywords:
        return 0.0
    corpus_tokens = _extract_keywords(f"{title} {summary}")
    if not corpus_tokens:
        return 0.0
    overlap = len(topic_keywords.intersection(corpus_tokens))
    return round(overlap / max(len(topic_keywords), 1), 4)


def _parse_arxiv_papers(
    xml_payload: str,
    topic_keywords: set[str],
) -> list[dict]:
    root = ET.fromstring(xml_payload)
    entries = root.findall("atom:entry", _ARXIV_NS)
    papers: list[dict] = []

    for entry in entries:
        paper_id = _normalize_text(
            (entry.findtext("atom:id", default="", namespaces=_ARXIV_NS) or "").split("/")[-1]
        )
        title = _normalize_text(
            entry.findtext("atom:title", default="", namespaces=_ARXIV_NS) or ""
        )
        summary = _normalize_text(
            entry.findtext("atom:summary", default="", namespaces=_ARXIV_NS) or ""
        )
        published = _normalize_text(
            entry.findtext("atom:published", default="", namespaces=_ARXIV_NS) or ""
        )
        updated = _normalize_text(
            entry.findtext("atom:updated", default="", namespaces=_ARXIV_NS) or ""
        )

        if not paper_id or not title:
            continue

        authors = [
            _normalize_text(a.findtext("atom:name", default="", namespaces=_ARXIV_NS) or "")
            for a in entry.findall("atom:author", _ARXIV_NS)
        ]
        authors = [a for a in authors if a]

        categories = [
            c.attrib.get("term", "").strip()
            for c in entry.findall("atom:category", _ARXIV_NS)
        ]
        categories = [c for c in categories if c]

        score = _relevance_score(topic_keywords, title, summary)
        papers.append(
            {
                "arxiv_id": paper_id,
                "title": title,
                "summary": summary,
                "authors": authors,
                "categories": categories,
                "published": published,
                "updated": updated,
                "url": f"https://arxiv.org/abs/{paper_id}",
                "relevance_score": score,
            }
        )

    return papers


# ---------------------------------------------------------------------------
# LangGraph Nodes for Research Workflow
# ---------------------------------------------------------------------------


async def _search_batch_node(state: ResearchWorkflowState) -> dict[str, Any]:
    """Search one batch of papers from arXiv."""
    topic = state["topic"]
    batch_index = state["batch_index"]
    start_index = state["start_index"] + (batch_index * state["max_results_per_batch"])

    query = quote_plus(topic)
    params = {
        "search_query": f"all:{query}",
        "start": str(start_index),
        "max_results": str(state["max_results_per_batch"]),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }

    headers = {
        "User-Agent": "arxiv-mcp-server/1.0",
        "Accept": "application/atom+xml",
    }

    try:
        async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
            for attempt in range(1, _ARXIV_MAX_RETRIES + 1):
                try:
                    response = await client.get(_ARXIV_API_URL, params=params)
                    response.raise_for_status()
                    break
                except httpx.HTTPStatusError as exc:
                    status_code = exc.response.status_code
                    if status_code in _ARXIV_RETRYABLE_STATUS_CODES and attempt < _ARXIV_MAX_RETRIES:
                        await asyncio.sleep(_ARXIV_BASE_BACKOFF_SECONDS * attempt)
                        continue
                    raise
                except httpx.HTTPError:
                    if attempt < _ARXIV_MAX_RETRIES:
                        await asyncio.sleep(_ARXIV_BASE_BACKOFF_SECONDS * attempt)
                        continue
                    raise

        topic_keywords = _extract_keywords(topic)
        papers = _parse_arxiv_papers(response.text, topic_keywords)

        new_collected = list(state["collected_papers"])
        for paper in papers:
            new_collected.append(paper)

        new_collected.sort(
            key=lambda p: (p.get("relevance_score", 0), p.get("published", "")),
            reverse=True,
        )

        return {
            "collected_papers": new_collected,
            "batch_index": batch_index + 1,
            "search_error": None,
        }

    except Exception as exc:
        logger.exception("arxiv_search_error")
        return {
            "search_error": f"Search failed: {str(exc)}",
            "batch_index": batch_index + 1,
        }


def _evaluate_evidence_node(state: ResearchWorkflowState) -> dict[str, Any]:
    """Evaluate if collected papers provide sufficient evidence."""
    papers = state["collected_papers"]
    target_papers = state["target_papers"]

    if not papers:
        summary = {
            "papers_collected": 0,
            "unique_categories": 0,
            "unique_years": 0,
            "average_relevance": 0.0,
            "top_relevance": 0.0,
            "sufficient": False,
            "reason": "No papers collected yet.",
        }
        return {
            "evidence_summary": summary,
            "should_continue": False,
        }

    categories = {c for p in papers for c in p.get("categories", [])}
    years = {
        p["published"][:4]
        for p in papers
        if len(p.get("published", "")) >= 4 and p["published"][:4].isdigit()
    }
    scores = [p.get("relevance_score", 0.0) for p in papers]

    min_required = min(target_papers, 10)
    avg_rel = round(mean(scores) if scores else 0.0, 4)
    top_rel = round(max(scores) if scores else 0.0, 4)

    sufficient = (
        len(papers) >= min_required
        and len(categories) >= 2
        and len(years) >= 2
        and (avg_rel >= 0.08 or top_rel >= 0.2)
    )

    reason = (
        f"Sufficient: {len(papers)} papers, {len(categories)} categories, {len(years)} years, avg relevance {avg_rel}."
        if sufficient
        else f"Need more: {len(papers)} papers, {len(categories)} categories, {len(years)} years, avg relevance {avg_rel}."
    )

    summary = {
        "papers_collected": len(papers),
        "unique_categories": len(categories),
        "unique_years": len(years),
        "average_relevance": avg_rel,
        "top_relevance": top_rel,
        "sufficient": sufficient,
        "reason": reason,
    }

    # Determine if we should continue searching
    should_continue = (
        not sufficient
        and len(papers) < target_papers * 2
        and state["batch_index"] < state["max_batches"]
    )

    return {
        "evidence_summary": summary,
        "should_continue": should_continue,
    }


def _router_continue_or_finalize(state: ResearchWorkflowState) -> str:
    """Route to continue searching or finalize results."""
    if state.get("search_error") or state.get("workflow_error"):
        return "finalize"
    if state["should_continue"]:
        return "search"
    return "finalize"


def _finalize_node(state: ResearchWorkflowState) -> dict[str, Any]:
    """Prepare final results."""
    final_papers = state["collected_papers"][: state["target_papers"]]
    return {
        "final_papers": final_papers,
        "final_summary": state["evidence_summary"],
    }


# ---------------------------------------------------------------------------
# Build Research Workflow Graph
# ---------------------------------------------------------------------------


def _build_research_graph():
    """Construct the LangGraph workflow for research."""
    graph_builder = StateGraph(ResearchWorkflowState)

    graph_builder.add_node("search", _search_batch_node)
    graph_builder.add_node("evaluate", _evaluate_evidence_node)
    graph_builder.add_node("finalize", _finalize_node)

    graph_builder.add_edge(START, "search")
    graph_builder.add_edge("search", "evaluate")
    graph_builder.add_conditional_edges(
        "evaluate",
        _router_continue_or_finalize,
        {
            "search": "search",
            "finalize": "finalize",
        },
    )
    graph_builder.add_edge("finalize", END)

    return graph_builder.compile()


_research_graph = _build_research_graph()


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def search_arxiv(topic: str, start: int, max_results: int) -> str:
    """Search the arXiv API for papers matching *topic*.

    Returns a JSON-encoded list of paper objects, each with fields:
      arxiv_id, title, summary, authors, categories, published, updated,
      url, relevance_score.

    Args:
        topic: The research topic query string.
        start: Zero-based offset for pagination.
        max_results: Maximum number of papers to retrieve.
    """
    query = quote_plus(topic)
    params = {
        "search_query": f"all:{query}",
        "start": str(start),
        "max_results": str(max_results),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }

    headers = {
        "User-Agent": "amzur-ai-chat/1.0 (+https://litellm.amzur.com)",
        "Accept": "application/atom+xml",
    }

    response: httpx.Response | None = None
    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        for attempt in range(1, _ARXIV_MAX_RETRIES + 1):
            try:
                response = await client.get(_ARXIV_API_URL, params=params)
                response.raise_for_status()
                break
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                if status_code in _ARXIV_RETRYABLE_STATUS_CODES and attempt < _ARXIV_MAX_RETRIES:
                    await asyncio.sleep(_ARXIV_BASE_BACKOFF_SECONDS * attempt)
                    continue
                raise
            except httpx.HTTPError:
                if attempt < _ARXIV_MAX_RETRIES:
                    await asyncio.sleep(_ARXIV_BASE_BACKOFF_SECONDS * attempt)
                    continue
                raise

    if response is None:
        raise RuntimeError("arXiv request did not return a response")

    topic_keywords = _extract_keywords(topic)
    papers = _parse_arxiv_papers(response.text, topic_keywords)
    return json.dumps(papers)


@mcp.tool()
def score_evidence(papers_json: str, target_max_papers: int) -> str:
    """Evaluate whether the collected papers provide sufficient evidence.

    Returns a JSON-encoded dict with keys:
      papers_collected, unique_categories, unique_years, average_relevance,
      top_relevance, sufficient, reason.

    Args:
        papers_json: JSON string produced by search_arxiv (list of paper dicts).
        target_max_papers: The user-requested maximum number of papers.
    """
    papers: list[dict] = json.loads(papers_json)

    if not papers:
        return json.dumps(
            {
                "papers_collected": 0,
                "unique_categories": 0,
                "unique_years": 0,
                "average_relevance": 0.0,
                "top_relevance": 0.0,
                "sufficient": False,
                "reason": "No relevant arXiv results yet.",
            }
        )

    categories = {c for p in papers for c in p.get("categories", [])}
    years = {
        p["published"][:4]
        for p in papers
        if len(p.get("published", "")) >= 4 and p["published"][:4].isdigit()
    }
    scores = [p.get("relevance_score", 0.0) for p in papers]

    min_required = min(target_max_papers, 10)
    avg_rel = round(mean(scores), 4)
    top_rel = round(max(scores), 4)

    sufficient = (
        len(papers) >= min_required
        and len(categories) >= 2
        and len(years) >= 2
        and (avg_rel >= 0.08 or top_rel >= 0.2)
    )

    if sufficient:
        reason = (
            f"Sufficient evidence: {len(papers)} papers, {len(categories)} categories, "
            f"{len(years)} publication years, avg relevance {avg_rel}."
        )
    else:
        reason = (
            f"Need more evidence. Current: {len(papers)} papers, {len(categories)} categories, "
            f"{len(years)} publication years, avg relevance {avg_rel}."
        )

    return json.dumps(
        {
            "papers_collected": len(papers),
            "unique_categories": len(categories),
            "unique_years": len(years),
            "average_relevance": avg_rel,
            "top_relevance": top_rel,
            "sufficient": sufficient,
            "reason": reason,
        }
    )


@mcp.tool()
async def run_research_workflow(
    topic: str,
    target_papers: int = 10,
    max_batches: int = 4,
    max_results_per_batch: int = 10,
) -> str:
    """Run a stateful research workflow powered by LangGraph.

    Orchestrates batched arXiv searches with evidence evaluation and
    automatic continuation until sufficient papers are collected.

    Returns a JSON-encoded dict with keys:
      success, final_papers (list), evidence_summary (dict), error (if any).

    Args:
        topic: The research topic query string.
        target_papers: Target number of papers to collect (default 10).
        max_batches: Maximum number of search batches (default 4).
        max_results_per_batch: Papers per batch (default 10).
    """
    initial_state: ResearchWorkflowState = {
        "topic": topic.strip(),
        "start_index": 0,
        "max_results_per_batch": max_results_per_batch,
        "max_batches": max_batches,
        "target_papers": target_papers,
        "batch_index": 0,
        "collected_papers": [],
        "search_error": None,
        "evidence_summary": {},
        "should_continue": True,
        "final_papers": [],
        "final_summary": {},
        "workflow_error": None,
    }

    try:
        # Run the LangGraph workflow
        final_state = await _research_graph.ainvoke(initial_state)

        return json.dumps(
            {
                "success": True,
                "final_papers": final_state.get("final_papers", []),
                "evidence_summary": final_state.get("final_summary", {}),
                "batches_executed": final_state.get("batch_index", 0),
                "error": None,
            }
        )

    except Exception as exc:
        logger.exception("research_workflow_error")
        return json.dumps(
            {
                "success": False,
                "final_papers": [],
                "evidence_summary": {},
                "error": f"Workflow failed: {str(exc)}",
            }
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run(transport="stdio")
