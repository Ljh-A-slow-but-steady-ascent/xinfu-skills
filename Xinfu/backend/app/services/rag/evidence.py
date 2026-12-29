"""Public evidence tool inputs shared by the MCP adapters."""

from pydantic import BaseModel, ConfigDict, Field


class SearchEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    queries: list[str] = Field(min_length=1, max_length=3)
    top_k: int = Field(default=8, ge=1, le=10)


class ReadEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_ids: list[str] = Field(min_length=1, max_length=5)
    include_neighbors: bool = True
    index_version: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")
