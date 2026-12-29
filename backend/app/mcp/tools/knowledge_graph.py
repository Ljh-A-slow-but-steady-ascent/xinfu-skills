"""The graph and phenotype tools share the same service as the workbench."""

from functools import partial
from typing import Literal
from urllib.parse import urlencode

from anyio import to_thread
from pydantic import Field

from backend.app.mcp.schemas import StrictModel
from backend.app.services.knowledge.graph_rag import GraphRagQuery


class GraphQuery(StrictModel):
    query: str = Field(default="", max_length=160)
    entity_id: str = Field(default="", max_length=160)
    kind: Literal["", "disease", "phenotype", "label", "category"] = ""
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=8, ge=1, le=20)


class GraphEvidence(StrictModel):
    evidence_id: str = Field(min_length=1, max_length=190)
    version: str | None = Field(default=None, max_length=160)


class PhenotypeSuggestion(StrictModel):
    case_id: str = Field(min_length=1, max_length=64)
    entity_id: str = Field(default="", max_length=160)
    proposed_id: str = Field(default="", max_length=24)
    excerpt: str = Field(default="", max_length=600)


class PhenotypeRanking(StrictModel):
    case_id: str = Field(min_length=1, max_length=64)
    job_id: str = Field(default="", max_length=64)


class KnowledgeTool:
    def __init__(self, name, description, request_model, callback):
        self.name = name
        self.description = description
        self.request_model = request_model
        self.callback = callback

    def input_schema(self):
        return self.request_model.model_json_schema()

    async def invoke(self, arguments, context):
        data = self.request_model.model_validate(arguments)
        return await to_thread.run_sync(partial(self.callback, data, context))


def graph_tools(services):
    def query(request, context):
        def public_entity(item):
            if not context.for_cloud:
                return item
            # The egress guard reserves the field "name" for patient identity.
            return {**{key: item[key] for key in ("id", "kind", "english", "summary", "aliases", "scope")},
                    "display_name": item["name"]}

        filters = dict(kind=request.kind, limit=request.limit, offset=request.offset)
        if request.entity_id:
            graph = services.knowledge.graph_entity(request.entity_id, **filters)
            if not graph:
                return {"items": []}
            return {**graph, "center": public_entity(graph["center"]),
                    "nodes": [public_entity(item) for item in graph["nodes"]],
                    "workbench_url": "/#knowledge?" + urlencode({"entity": graph["center"]["id"]})}
        result = services.knowledge.graph_search(query=request.query, **filters)
        return {**result, "items": [public_entity(item) for item in result["items"]]}

    def evidence(request, _):
        item = services.knowledge.graph_evidence(request.evidence_id, request.version)
        if not item:
            return {"evidence": None}
        return {"evidence": item, "workbench_url": "/#knowledge?" + urlencode(
            {"evidence": request.evidence_id, "version": item["release"]})}

    def owns(case_id, context):
        if context.user_id is None or not services.repository.case_belongs_to_user(case_id, context.user_id):
            raise PermissionError("请选择当前医生名下的病例")

    def suggest(request, context):
        owns(request.case_id, context)
        suggestions = services.phenotypes.suggestions(
            request.case_id, proposed_id=request.proposed_id, excerpt=request.excerpt)
        args = {"case": request.case_id}
        if request.entity_id:
            args["entity"] = request.entity_id
        if request.proposed_id and suggestions:
            args.update({"suggested": suggestions[0]["hpo_id"], "ref": suggestions[0]["excerpt_ref"]})
        return {"suggestions": suggestions, "questions": services.phenotypes.questions(request.case_id),
                "workbench_url": "/#knowledge?" + urlencode(args)}

    def rank(request, context):
        owns(request.case_id, context)
        job = (services.phenotypes.get_job(request.case_id, request.job_id) if request.job_id
               else services.phenotypes.start(request.case_id))
        args = {"case": request.case_id}
        if job:
            args["job"] = job["job_id"]
        return {"job": job, "workbench_url": "/#knowledge?" + urlencode(args)}

    def joint_search(request, context):
        return services.knowledge.search_graph_rag(**request.model_dump(), case_id=context.case_id, compact=True)

    return [
        KnowledgeTool("search_graph_rag", "Retrieve sourced graph paths and related medical passages with readable citation IDs.",
                      GraphRagQuery, joint_search),
        KnowledgeTool("query_knowledge_graph", "Search entities or read directed one-hop associations and evidence IDs.", GraphQuery, query),
        KnowledgeTool("read_graph_evidence", "Read the source, locator and excerpt for a graph evidence ID.", GraphEvidence, evidence),
        KnowledgeTool("suggest_case_phenotypes", "Find pending HPO suggestions from a case's exact history and ask up to two evidence-backed questions.", PhenotypeSuggestion, suggest),
        KnowledgeTool("rank_case_phenotypes", "Queue LIRICAL for the case's confirmed phenotype snapshot, or read a previous job by ID.", PhenotypeRanking, rank),
    ]
