from typing import Any, Literal

from pydantic import BaseModel, Field


class DbSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)


class DbSearchResponse(BaseModel):
    success: bool = True
    queryType: Literal["table", "count"]
    generatedSql: str
    data: list[dict[str, Any]] | dict[str, Any]
