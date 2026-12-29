from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from mcp.server.fastmcp import FastMCP

from backend.app.mcp.factory import create_tool_registry
from backend.app.mcp.schemas import ToolContext
from backend.app.services.container import ServiceContainer, create_service_container


def create_mcp_server(services: ServiceContainer | None = None) -> FastMCP:
    services = services or create_service_container()
    registry = create_tool_registry(services)
    server = FastMCP(
        name="xinfu-local-tools",
        instructions=(
            "Xinfu public-web search and reading, evidence, care-pathway, guideline, and privacy tools. "
            "Never request or return raw medical image bytes or patient identity."
        ),
    )

    @server.tool(structured_output=True)
    async def get_visual_evidence(case_id: str) -> dict[str, Any]:
        """Read persisted local visual evidence; raw images are never returned."""
        call = await registry.invoke(
            "get_visual_evidence",
            {"case_id": case_id},
            clinician_context(case_id),
        )
        return call.result

    @server.tool(structured_output=True)
    async def get_triage_result(case_id: str) -> dict[str, Any]:
        """Read the immutable deterministic TriagePolicy result."""
        call = await registry.invoke(
            "get_triage_result",
            {"case_id": case_id},
            clinician_context(case_id),
        )
        return call.result

    @server.tool(structured_output=True)
    async def search_guideline(
        query: str, case_id: str | None = None, top_k: int = 3
    ) -> dict[str, Any]:
        """Search only the local triage and referral guideline collection."""
        call = await registry.invoke(
            "search_guideline",
            {"query": query, "case_id": case_id, "top_k": top_k},
            clinician_context(case_id),
        )
        return call.result

    @server.tool(structured_output=True)
    async def search_evidence(queries: list[str], top_k: int = 8) -> dict[str, Any]:
        """Search local evidence snippets; the calling agent chooses rewritten queries."""
        call = await registry.invoke("search_evidence", {"queries": queries, "top_k": top_k})
        return call.result

    @server.tool(structured_output=True)
    async def read_evidence(evidence_ids: list[str], include_neighbors: bool = True,
                            index_version: str | None = None) -> dict[str, Any]:
        """Read complete evidence paragraphs and their neighboring context."""
        call = await registry.invoke("read_evidence", {
            "evidence_ids": evidence_ids, "include_neighbors": include_neighbors,
            "index_version": index_version})
        return call.result

    @server.tool(structured_output=True)
    async def get_care_pathway(case_id: str) -> dict[str, Any]:
        """Read the next-care pathway bound to the policy result."""
        call = await registry.invoke(
            "get_care_pathway",
            {"case_id": case_id},
            clinician_context(case_id),
        )
        return call.result

    @server.tool(structured_output=True)
    async def get_privacy_report(case_id: str) -> dict[str, Any]:
        """Read audited facts about outbound case data and image locality."""
        call = await registry.invoke(
            "get_privacy_report",
            {"case_id": case_id},
            clinician_context(case_id),
        )
        return call.result

    @server.tool(structured_output=True)
    async def web_search(query: str, top_k: int = 5, time_range: str | None = None) -> dict[str, Any]:
        """Search public webpages for information across topics."""
        call = await registry.invoke(
            "web_search", {"query": query, "top_k": top_k, "time_range": time_range},
            ToolContext(channel="http", destination="public_search_engines"),
        )
        return call.result

    @server.tool(structured_output=True)
    async def read_webpage(url: str, max_chars: int = 14000, focus: str | None = None) -> dict[str, Any]:
        """Read public webpage content to verify search results or a supplied URL."""
        return (await registry.invoke("read_webpage", {"url": url, "max_chars": max_chars, "focus": focus})).result

    @server.tool(structured_output=True)
    async def get_weather(city: str, country_code: str | None = None, days: int = 1) -> dict[str, Any]:
        """Read current weather and forecast for a user-specified city."""
        return (await registry.invoke("get_weather", {"city": city, "country_code": country_code, "days": days},
                                     ToolContext(channel="http", destination="api.open-meteo.com"))).result

    @server.tool(structured_output=True)
    async def search_graph_rag(query: str = "", entity_ids: list[str] | None = None, top_k: int = 8) -> dict[str, Any]:
        """Retrieve directed graph paths and medical documents for the same question."""
        return (await registry.invoke("search_graph_rag", dict(
            query=query, entity_ids=entity_ids or [], top_k=top_k))).result

    @server.tool(structured_output=True)
    async def query_knowledge_graph(query: str = "", entity_id: str = "", kind: str = "",
                                    offset: int = 0, limit: int = 8) -> dict[str, Any]:
        """Find entities or read directed associations in the public knowledge graph."""
        return (await registry.invoke("query_knowledge_graph", dict(
            query=query, entity_id=entity_id, kind=kind, offset=offset, limit=limit))).result

    @server.tool(structured_output=True)
    async def read_graph_evidence(evidence_id: str, version: str | None = None) -> dict[str, Any]:
        """Read the source, locator and relevant excerpt for a graph connection."""
        return (await registry.invoke("read_graph_evidence", dict(evidence_id=evidence_id, version=version))).result

    def clinician_context(case_id: str) -> ToolContext:
        configured = os.getenv("XINFU_MCP_USER_ID", "")
        return ToolContext(case_id=case_id, user_id=int(configured) if configured.isdigit() else None)

    @server.tool(structured_output=True)
    async def suggest_case_phenotypes(case_id: str, entity_id: str = "", proposed_id: str = "",
                                      excerpt: str = "") -> dict[str, Any]:
        """Read pending suggestions and follow-up questions for the configured clinician's case."""
        return (await registry.invoke("suggest_case_phenotypes", dict(
            case_id=case_id, entity_id=entity_id, proposed_id=proposed_id, excerpt=excerpt),
            clinician_context(case_id))).result

    @server.tool(structured_output=True)
    async def rank_case_phenotypes(case_id: str, job_id: str = "") -> dict[str, Any]:
        """Start phenotype-only ranking using confirmed observations, or read a job."""
        return (await registry.invoke("rank_case_phenotypes", dict(case_id=case_id, job_id=job_id),
                                      clinician_context(case_id))).result

    return server


mcp = create_mcp_server()


if __name__ == "__main__":
    canonical = os.getenv("XINFU_LIGHTRAG_ROOT") or str(Path(__file__).resolve().parents[3] / "data/knowledge/lightrag")
    os.environ.setdefault("XINFU_LIGHTRAG_PUBLISH_ROOT", canonical)
    # The file-backed SDK takes an exclusive lock even for query-only access.
    with TemporaryDirectory(prefix="xinfu-mcp-index-") as directory:
        os.environ["XINFU_LIGHTRAG_ROOT"] = directory
        from backend.app.services.knowledge.light_index import reader

        try:
            mcp.run(transport="stdio")
        finally:
            reader.close()
