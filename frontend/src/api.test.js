import assert from "node:assert/strict";
import test from "node:test";
import { authApi, followAgentRun, request } from "./api.js";

test("protected 401 expires the UI session; wrong login credentials do not", async (t) => {
  const events = [];
  t.mock.method(globalThis, "fetch", async () => new Response('{"detail":"请先登录"}', { status: 401 }));
  const previous = globalThis.window;
  globalThis.window = { dispatchEvent: (event) => events.push(event.type) };
  t.after(() => { if (previous === undefined) delete globalThis.window; else globalThis.window = previous; });
  await assert.rejects(request("/v1/agent/runs/DSH_test"), { status: 401 });
  assert.deepEqual(events, ["xinfu:unauthorized"]);
  await assert.rejects(request("/v1/auth/login"), { status: 401 });
  await assert.rejects(authApi.trial(), { status: 401 });
  assert.equal(events.length, 1);
});

test("non-JSON upstream errors retain the HTTP status", async (t) => {
  t.mock.method(globalThis, "fetch", async () => new Response("Bad Gateway", { status: 502 }));
  await assert.rejects(request("/health"), { status: 502, message: "Bad Gateway" });
});

test("the agent stream emits complete snapshots when NDJSON spans network frames", async (t) => {
  t.mock.method(globalThis, "fetch", async (path, options) => {
    assert.equal(path, "/v1/agent/runs/DSH_test/stream");
    assert.equal(options.headers.get("Authorization"), "Bearer session");
    const chunks = [
      '{"status":"RUNNING","assistant_text":"已"}\n{"status":"COM',
      'PLETED","result":{"chat":{"response":"已经完成"}}}\n',
    ];
    const body = new ReadableStream({start(controller) {
      for (const chunk of chunks) controller.enqueue(new TextEncoder().encode(chunk));
      controller.close();
    }});
    return new Response(body, {headers: {"content-type": "application/x-ndjson"}});
  });
  const snapshots = [];
  const result = await followAgentRun("DSH_test", "session", undefined, snapshot => snapshots.push(snapshot));
  assert.deepEqual(snapshots.map(snapshot => snapshot.status), ["RUNNING", "COMPLETED"]);
  assert.equal(snapshots[0].assistant_text, "已");
  assert.equal(result.result.chat.response, "已经完成");
});
