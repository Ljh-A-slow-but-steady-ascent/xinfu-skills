"""A guest must never run business handlers in the account workspace."""
import asyncio
import hashlib
from types import SimpleNamespace

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.trial.gateway import ENTRY, TrialGateway


class PoolFull(Exception):
    pass


class Pool:
    def __init__(self):
        self.leases = {}
        self.next_port = 28300

    def create(self, digest):
        if len(self.leases) >= 2:
            raise PoolFull()
        self.next_port += 1
        lease = self.leases[digest] = SimpleNamespace(
            port=self.next_port, bearer=f"private-{self.next_port}",
            user={"username": f"user-{self.next_port}"}, case_id=f"case-{self.next_port}",
        )
        return lease

    def resolve(self, digest):
        return self.leases.get(digest)

    def release(self, digest):
        del self.leases[digest]


class ChunkStream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


def test_guests_and_account_use_separate_workspaces():
    pool = Pool()
    seen = []

    async def worker(request):
        seen.append((request, await request.aread()))
        if request.url.path.endswith("/redirect"):
            return httpx.Response(307, headers={"location": f"{request.url}/"}, stream=ChunkStream([]))
        return httpx.Response(206, headers={
            "content-type": "application/x-ndjson", "content-range": "bytes 0-11/12",
            "set-cookie": "upstream=private", "x-worker-private": "private",
        }, stream=ChunkStream([b'{"a":1}\n', b'{"b":2}\n']))

    gateway = TrialGateway(pool, PoolFull, transport=httpx.MockTransport(worker))
    app = FastAPI()
    app.middleware("http")(gateway.dispatch)
    app.add_api_route(ENTRY, gateway.enter, methods=["POST"])

    @app.get("/v1/cases")
    def account_cases():
        return {"account": True}

    with TestClient(app) as client:
        assert client.post(ENTRY, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        alice, bob = [client.post(ENTRY).json() for _ in range(2)]
        assert client.post(ENTRY).status_code == 429
        assert alice["user"] != bob["user"]
        assert alice["case_id"] != bob["case_id"]
        assert alice["access_token"] != bob["access_token"]
        assert client.get("/v1/cases", headers={"Authorization": "Bearer account"}).json() == {"account": True}

        for visitor in (alice, bob):
            token = visitor["access_token"]
            digest = hashlib.sha256(token.encode()).hexdigest()
            auth = {"Authorization": "Bearer " + token}
            response = client.post("/v1/evidence?name=%E7%97%87", content=b"a" * 8138, headers={
                **auth, "Content-Type": "application/octet-stream", "Range": "bytes=0-11",
                "Cookie": "account=outside", "X-Forwarded-Host": "outside",
            })
            assert response.status_code == 206
            assert response.content == b'{"a":1}\n{"b":2}\n'
            assert response.headers["content-range"] == "bytes 0-11/12"
            assert not {"set-cookie", "x-worker-private"}.intersection(response.headers)
            request, body = seen[-1]
            assert request.url.host == "127.0.0.1"
            assert request.url.port == pool.leases[digest].port
            assert request.headers["authorization"] == "Bearer " + pool.leases[digest].bearer
            assert not {"cookie", "x-forwarded-host"}.intersection(request.headers)
            assert request.headers["range"] == "bytes=0-11"
            assert request.url.params["name"] == "症"
            assert body == b"a" * 8138
            redirect = client.get("/v1/redirect", headers=auth, follow_redirects=False)
            assert redirect.headers["location"] == "/v1/redirect/"
            assert client.post("/v1/auth/login", headers=auth).status_code == 403
            assert client.post("/v1/auth/logout", headers=auth).status_code == 200
            assert client.get("/v1/cases", headers=auth).status_code == 401

        assert client.get("/v1/cases", headers={"Authorization": "Bearer trial_bad"}).status_code == 401
        assert not pool.leases
    asyncio.run(gateway.client.aclose())
