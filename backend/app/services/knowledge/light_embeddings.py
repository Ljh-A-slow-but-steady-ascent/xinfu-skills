"""Versioned embedding identities used by immutable LightRAG releases."""
from dataclasses import dataclass
import os

from backend.app.services.privacy.network import hospital_endpoint


@dataclass(frozen=True)
class LightEmbedding:
    version: str
    name: str
    storage_model: str
    dimensions: int
    max_tokens: int

    @property
    def backend(self):
        return "LightRAG mix · " + self.name

    async def encode(self, texts):
        import httpx
        from lightrag.llm.openai import openai_embed

        url = os.getenv("XINFU_LIGHTRAG_EMBED_URL")
        if not url:
            raise RuntimeError("未配置本机 BGE-M3 向量服务")
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=18) as http:
            return await openai_embed.func(
                list(texts), model=self.name, base_url=hospital_endpoint(url), api_key="local",
                client_configs={"http_client": http, "max_retries": 0, "timeout": 18},
            )


BGE_M3 = LightEmbedding("BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181",
                        "BAAI/bge-m3", "bge-m3-5617a9f", 1024, 2048)
BY_VERSION = {BGE_M3.version: BGE_M3}
