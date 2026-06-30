from typing import Any, Literal

from pydantic import BaseModel


class SheetQueryResponse(BaseModel):
    success: bool = True
    sourceType: Literal["upload", "google_sheet"]
    sourceName: str
    worksheetName: str | None = None
    rowCount: int
    columnCount: int
    columns: list[str]
    answer: str
    previewRows: list[dict[str, Any]]
    intermediateSteps: list[str]
