import json
import logging
import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import datetime
from statistics import mean
from typing import Any
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from openai import OpenAIError

from ..ai.llm import llm
from ..schemas.research_digest import ResearchDigestRequest


logger = logging.getLogger(__name__)

_ARXIV_API_URL = "https://export.arxiv.org/api/query"
_ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom"}
_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "into",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
}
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


@dataclass
class ParsedPaper:
    arxiv_id: str
    title: str
    summary: str
    authors: list[str]
    categories: list[str]
    published: str
    updated: str
    url: str
    relevance_score: float


def _sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=True)}\n\n"


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _extract_keywords(text: str) -> set[str]:
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9-]{2,}", text.lower())
    return {token for token in tokens if token not in _STOPWORDS}


def _relevance_score(topic_keywords: set[str], title: str, summary: str) -> float:
    if not topic_keywords:
        return 0.0

    corpus_tokens = _extract_keywords(f"{title} {summary}")
    if not corpus_tokens:
        return 0.0

    overlap = len(topic_keywords.intersection(corpus_tokens))
    return round(overlap / max(len(topic_keywords), 1), 4)


def _parse_arxiv_papers(xml_payload: str, topic_keywords: set[str]) -> list[ParsedPaper]:
    root = ET.fromstring(xml_payload)
    entries = root.findall("atom:entry", _ARXIV_NS)
    papers: list[ParsedPaper] = []

    for entry in entries:
        paper_id = _normalize_text((entry.findtext("atom:id", default="", namespaces=_ARXIV_NS) or "").split("/")[-1])
        title = _normalize_text(entry.findtext("atom:title", default="", namespaces=_ARXIV_NS) or "")
        summary = _normalize_text(entry.findtext("atom:summary", default="", namespaces=_ARXIV_NS) or "")
        published = _normalize_text(entry.findtext("atom:published", default="", namespaces=_ARXIV_NS) or "")
        updated = _normalize_text(entry.findtext("atom:updated", default="", namespaces=_ARXIV_NS) or "")

        if not paper_id or not title:
            continue

        authors = [
            _normalize_text(author.findtext("atom:name", default="", namespaces=_ARXIV_NS) or "")
            for author in entry.findall("atom:author", _ARXIV_NS)
        ]
        authors = [author for author in authors if author]

        categories = [category.attrib.get("term", "").strip() for category in entry.findall("atom:category", _ARXIV_NS)]
        categories = [category for category in categories if category]

        relevance_score = _relevance_score(topic_keywords, title, summary)
        papers.append(
            ParsedPaper(
                arxiv_id=paper_id,
                title=title,
                summary=summary,
                authors=authors,
                categories=categories,
                published=published,
                updated=updated,
                url=f"https://arxiv.org/abs/{paper_id}",
                relevance_score=relevance_score,
            )
        )

    return papers


async def _search_arxiv_batch(topic: str, start: int, max_results: int) -> list[ParsedPaper]:
    query = quote_plus(topic)
    params = {
        "search_query": f"all:{query}",
        "start": str(start),
        "max_results": str(max_results),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }

    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(_ARXIV_API_URL, params=params)
        response.raise_for_status()

    topic_keywords = _extract_keywords(topic)
    return _parse_arxiv_papers(response.text, topic_keywords)


def _evidence_summary(papers: list[ParsedPaper], target_max_papers: int) -> dict[str, Any]:
    if not papers:
        return {
            "papers_collected": 0,
            "unique_categories": 0,
            "unique_years": 0,
            "average_relevance": 0.0,
            "top_relevance": 0.0,
            "sufficient": False,
            "reason": "No relevant arXiv results yet.",
        }

    categories = {category for paper in papers for category in paper.categories}
    years = {paper.published[:4] for paper in papers if len(paper.published) >= 4 and paper.published[:4].isdigit()}
    scores = [paper.relevance_score for paper in papers]

    min_required = min(target_max_papers, 10)
    average_relevance = round(mean(scores), 4)
    top_relevance = round(max(scores), 4)

    sufficient = (
        len(papers) >= min_required
        and len(categories) >= 2
        and len(years) >= 2
        and (average_relevance >= 0.08 or top_relevance >= 0.2)
    )

    if sufficient:
        reason = (
            f"Sufficient evidence: {len(papers)} papers, {len(categories)} categories, "
            f"{len(years)} publication years, avg relevance {average_relevance}."
        )
    else:
        reason = (
            f"Need more evidence. Current: {len(papers)} papers, {len(categories)} categories, "
            f"{len(years)} publication years, avg relevance {average_relevance}."
        )

    return {
        "papers_collected": len(papers),
        "unique_categories": len(categories),
        "unique_years": len(years),
        "average_relevance": average_relevance,
        "top_relevance": top_relevance,
        "sufficient": sufficient,
        "reason": reason,
    }


def _build_paper_context(papers: list[ParsedPaper], objective: str | None) -> str:
    objective_line = f"Digest objective: {objective.strip()}\n\n" if objective and objective.strip() else ""
    lines = [objective_line, "Evidence papers:"]

    for index, paper in enumerate(papers, start=1):
        summary = paper.summary[:900]
        authors = ", ".join(paper.authors[:6]) if paper.authors else "Unknown"
        categories = ", ".join(paper.categories[:5]) if paper.categories else "Unspecified"
        lines.append(
            f"Paper #{index}\n"
            f"Title: {paper.title}\n"
            f"arXiv: {paper.arxiv_id}\n"
            f"Published: {paper.published}\n"
            f"Authors: {authors}\n"
            f"Categories: {categories}\n"
            f"Relevance: {paper.relevance_score}\n"
            f"Summary: {summary}\n"
            f"URL: {paper.url}\n"
        )

    return "\n".join(lines).strip()


def _paper_to_payload(paper: ParsedPaper) -> dict[str, Any]:
    return {
        "arxiv_id": paper.arxiv_id,
        "title": paper.title,
        "summary": paper.summary,
        "authors": paper.authors,
        "categories": paper.categories,
        "published": paper.published,
        "updated": paper.updated,
        "url": paper.url,
        "relevance_score": paper.relevance_score,
    }


async def stream_research_digest(
    request: ResearchDigestRequest,
    user_email: str,
) -> AsyncGenerator[str, None]:
    topic = request.topic.strip()
    objective = (request.objective or "").strip() or None

    collected: list[ParsedPaper] = []
    seen_ids: set[str] = set()
    batch_size = 10
    sufficiency: dict[str, Any] = {
        "papers_collected": 0,
        "unique_categories": 0,
        "unique_years": 0,
        "average_relevance": 0.0,
        "top_relevance": 0.0,
        "sufficient": False,
        "reason": "No evidence collected yet.",
    }

    try:
        yield _sse("progress", {"stage": "start", "message": "Starting autonomous arXiv evidence collection..."})

        for batch_index in range(request.max_batches):
            start = batch_index * batch_size
            yield _sse(
                "progress",
                {
                    "stage": "search",
                    "message": f"Searching arXiv batch {batch_index + 1}/{request.max_batches}...",
                    "batch": batch_index + 1,
                },
            )

            batch_papers = await _search_arxiv_batch(topic=topic, start=start, max_results=batch_size)
            if not batch_papers:
                yield _sse("progress", {"stage": "search", "message": "No more arXiv results available."})
                break

            for paper in batch_papers:
                if paper.arxiv_id in seen_ids:
                    continue
                seen_ids.add(paper.arxiv_id)
                collected.append(paper)

            collected.sort(key=lambda paper: (paper.relevance_score, paper.published), reverse=True)
            collected = collected[: max(request.max_papers * 2, request.max_papers)]

            sufficiency = _evidence_summary(collected, request.max_papers)
            yield _sse(
                "evidence",
                {
                    "summary": sufficiency,
                    "sample_size": len(collected),
                },
            )

            if sufficiency["sufficient"] or len(collected) >= request.max_papers:
                break

        selected = collected[: request.max_papers]
        if not selected:
            yield _sse(
                "error",
                {
                    "message": "No arXiv papers were found for this topic. Try broader keywords.",
                },
            )
            yield "event: done\ndata: \n\n"
            return

        yield _sse(
            "papers",
            {
                "papers": [_paper_to_payload(paper) for paper in selected],
                "summary": sufficiency,
            },
        )

        context_block = _build_paper_context(selected, objective)
        yield _sse("progress", {"stage": "synthesis", "message": "Generating structured digest sections..."})

        sections_output: list[dict[str, str]] = []
        for section_title, section_instruction in _SECTIONS:
            yield _sse("section_start", {"section": section_title})

            section_prompt = (
                "You are a rigorous research analyst.\n"
                "Write only markdown content for the requested section title.\n"
                "Use evidence citations like [Paper #3] in key claims.\n"
                "Avoid generic statements and avoid repeating prior sections.\n\n"
                f"Topic: {topic}\n"
                f"Section title: {section_title}\n"
                f"Section task: {section_instruction}\n\n"
                f"{context_block}"
            )

            section_text_parts: list[str] = []
            async for token in llm.astream(
                [
                    SystemMessage(content="You produce concise, evidence-grounded research digest sections in markdown."),
                    HumanMessage(content=section_prompt),
                ],
                config={"metadata": {"user_email": user_email}},
            ):
                chunk = getattr(token, "content", str(token))
                if not chunk:
                    continue
                section_text_parts.append(chunk)
                yield _sse("section_chunk", {"section": section_title, "chunk": chunk})

            section_text = "".join(section_text_parts).strip()
            sections_output.append({"section": section_title, "content": section_text})
            yield _sse("section_end", {"section": section_title})

        yield _sse(
            "complete",
            {
                "topic": topic,
                "objective": objective,
                "generated_at": datetime.utcnow().isoformat() + "Z",
                "evidence": sufficiency,
                "paper_count": len(selected),
                "sections": sections_output,
            },
        )
        yield "event: done\ndata: \n\n"
    except httpx.HTTPError as exc:
        logger.exception("research_digest_arxiv_request_failed")
        yield _sse("error", {"message": f"arXiv request failed: {str(exc)}"})
        yield "event: done\ndata: \n\n"
    except (OpenAIError, ValueError) as exc:
        logger.exception("research_digest_llm_failed")
        yield _sse("error", {"message": f"Digest generation failed: {str(exc)}"})
        yield "event: done\ndata: \n\n"
    except Exception as exc:
        logger.exception("research_digest_unexpected_failure")
        yield _sse("error", {"message": f"Unexpected error: {str(exc)}"})
        yield "event: done\ndata: \n\n"
