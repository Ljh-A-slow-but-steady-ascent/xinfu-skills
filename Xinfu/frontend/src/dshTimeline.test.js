import assert from "node:assert/strict";
import test from "node:test";
import { projectDshSteps, toolOutcome } from "./dshTimeline.js";

test("the runtime moves a tool from selection to completion with a single row", () => {
  const sdk = (type, rest) => ({
    event_type: "dsh_session",
    payload: { type, turn: 1, step: 1, ...rest },
  });
  const events = [
    sdk("step/start"),
    sdk("tool/call", { call_id: "call", tool: "xinfu_evidence" }),
  ];
  assert.deepEqual(
    projectDshSteps(events).map((x) => x.status),
    ["done", "running"],
  );
  const details = {
    call_id: "call",
    tool: "xinfu_evidence",
    result: { status: "ok", data: {} },
  };
  events.push(
    { event_type: "tool", payload: details },
    sdk("tool/result", { call_id: "call", ok: true }),
  );
  const result = projectDshSteps(events);
  assert.deepEqual(
    result.map((x) => x.status),
    ["done", "done"],
  );
  assert.equal(result.at(-1).details, details);
});


test("a tool's declared purpose is visible before any result is received", () => {
  const [step] = projectDshSteps([{ event_type: "dsh_session", payload: {
    type: "tool/call", call_id: "c1", tool: "xinfu_evidence", purpose: "核对候选与疾病的关系",
  } }]);
  assert.equal(step.purpose, "核对候选与疾病的关系");
  assert.equal(toolOutcome(step.tool, step.details?.result), "");
  assert.match(toolOutcome(step.tool, { status: "ok", data: {
    citations: [{ id: "XP:risk" }], related: [{ subject: "色素性干皮病", relation: "风险升高",
      object: "基底细胞癌", evidence_id: "XP:risk" }],
  } }), /色素性干皮病 → 风险升高 → 基底细胞癌/);
});
