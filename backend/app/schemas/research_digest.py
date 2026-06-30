from pydantic import BaseModel, Field


class ResearchDigestRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=300)
    objective: str | None = Field(default=None, max_length=1000)
    max_papers: int = Field(default=12, ge=4, le=40)
    max_batches: int = Field(default=4, ge=1, le=8)


class ResearchDigestPaper(BaseModel):
    arxiv_id: str
    title: str
    summary: str
    authors: list[str]
    categories: list[str]
    published: str
    updated: str
    url: str
    relevance_score: float


class ResearchEvidenceSummary(BaseModel):
    papers_collected: int
    unique_categories: int
    unique_years: int
    average_relevance: float
    top_relevance: float
    sufficient: bool
    reason: str
