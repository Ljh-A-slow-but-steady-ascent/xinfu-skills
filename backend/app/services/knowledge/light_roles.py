"""OpenAI-compatible LightRAG role bindings for institution-controlled endpoints."""
import os

from backend.app.services.privacy.network import hospital_endpoint

DEEPSEEK_CHAT_ENDPOINT = "https://api.deepseek.com"


def role_endpoint(role, *, public_ingest=False):
    prefix = f"XINFU_{role.upper()}_LLM_"
    model = os.getenv(prefix + "MODEL")
    if not model:
        return None
    url = os.getenv(prefix + "URL") or os.getenv("XINFU_LOCAL_LLM_URL", "")
    ingestion = role in {"extract", "vlm"}
    if ingestion and not public_ingest:
        return None
    if url.rstrip("/") == DEEPSEEK_CHAT_ENDPOINT:
        flag = "XINFU_LIGHTRAG_ALLOW_PUBLIC_INGEST" if ingestion else "XINFU_LIGHTRAG_ALLOW_OFFICIAL"
        if os.getenv(flag) != "1":
            raise ValueError("LightRAG 未启用 DeepSeek 官方端点")
        token = os.getenv(prefix + "TOKEN") or os.getenv("DEEPSEEK_API_KEY")
        if not token:
            raise ValueError("未配置 DeepSeek API 凭据")
        return DEEPSEEK_CHAT_ENDPOINT, model, token
    token = os.getenv(prefix + "TOKEN") or os.getenv("XINFU_LOCAL_LLM_TOKEN") or "local"
    return hospital_endpoint(url), model, token


def role_configs(*, public_ingest=False):
    from lightrag.llm_roles import RoleLLMConfig
    from functools import partial
    configs = {}
    for role in ("extract", "keywords", "query", "vlm"):
        settings = role_endpoint(role, public_ingest=public_ingest)
        if settings:
            sdk_role = "keyword" if role == "keywords" else role
            configs[sdk_role] = RoleLLMConfig(func=partial(complete, settings, role=role), max_async=1,
                                          timeout=90, metadata={"model": settings[1]})
    return configs


async def complete(settings, prompt, system_prompt=None, history_messages=None, *, role=None, **kwargs):
    import httpx
    from lightrag.llm.openai import openai_complete_if_cache
    url, model, token = settings
    if url == DEEPSEEK_CHAT_ENDPOINT:
        kwargs["extra_body"] = {**(kwargs.get("extra_body") or {}), "thinking": {"type": "disabled"}}
        kwargs["enable_cot"] = False
        kwargs.setdefault("max_tokens", 2400 if role == "extract" else 1200)

    async def request(client):
        return await openai_complete_if_cache(model, prompt, system_prompt=system_prompt,
            history_messages=history_messages, base_url=url, api_key=token,
            openai_client_configs={"http_client": client, "max_retries": 0}, **kwargs)

    if kwargs.get("stream"):
        async def stream():
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=35) as client:
                response = await request(client)
                if isinstance(response, str):
                    yield response
                else:
                    async for delta in response:
                        yield delta
        return stream()
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=75) as client:
        return await request(client)


class IntranetReranker:
    """Cohere-compatible transport for the SDK's rerank_model_func hook."""

    def __init__(self, url, model, token, min_score):
        self.url = hospital_endpoint(url)
        self.model = model
        self.token = token
        self.min_score = min_score
        self.completed = 0

    @classmethod
    def configured(cls):
        url = os.getenv("XINFU_LIGHTRAG_RERANK_URL")
        model = os.getenv("XINFU_LIGHTRAG_RERANK_MODEL")
        if not url or not model:
            raise RuntimeError("LightRAG 原生检索需要院内重排服务")
        try:
            min_score = float(os.getenv("XINFU_LIGHTRAG_RERANK_MIN_SCORE", "0.5"))
            if not 0 < min_score <= 1:
                raise ValueError
            return cls(url, model, os.getenv("XINFU_LIGHTRAG_RERANK_TOKEN", ""), min_score)
        except ValueError as exc:
            raise RuntimeError("LightRAG 院内重排服务地址或分数阈值无效") from exc

    async def __call__(self, *, query, documents, top_n=None):
        import httpx
        from lightrag.utils import normalize_rerank_result

        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        payload = {"model": self.model, "query": query, "documents": documents, "top_n": top_n}
        try:
            # Long passages are scored in GPU batches. Leave the published lookup
            # time to finish while still failing promptly if the service is down.
            timeout = httpx.Timeout(20, connect=2)
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=timeout) as client:
                response = await client.post(self.url, headers=headers, json=payload)
                response.raise_for_status()
                rows = response.json()["results"]
            if not isinstance(rows, list) or not rows:
                raise ValueError
            scores = [normalize_rerank_result(row, len(documents))[0] for row in rows]
            if any(score is None or not 0 <= score["relevance_score"] <= 1 for score in scores):
                raise ValueError
        except httpx.TimeoutException:
            raise RuntimeError("LightRAG 院内重排服务响应超时") from None
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            raise RuntimeError("LightRAG 院内重排服务未返回有效的相关性分数") from None
        self.completed += 1
        return scores
