import { appendFileSync, readFileSync } from "node:fs";
import Schema from "@deepseek-ai/schemastery";
import { defineTool } from "@deepseek-ai/dsh-tools";

export const name = "xinfu-clinical";
export const inject = ["tools"];
export const Config = Schema.object({
  plugin: Schema.union([
    "case",
    "visual",
    "evidence",
    "phenotype",
    "reasoning",
  ]).required(),
});

const plugins = JSON.parse(
  readFileSync(new URL("./plugins.json", import.meta.url), "utf8"),
);

export function apply(ctx, { plugin }) {
  if (plugin === "reasoning") {
    installAssistantRelay(ctx);
    return;
  }
  if (process.env.XINFU_DSH_CASE_ASSISTANT === "1" && !["case", "evidence"].includes(plugin)) return;
  for (const [tool, spec] of Object.entries(plugins[plugin].tools)) {
    ctx.tools.register(
      defineTool({
        name: tool,
        description: spec.description,
        parameters: {
          ...spec.parameters,
          purpose: {
            type: "string",
            required: true,
            description:
              "给医生看的一句本步目的，说明要核对的问题或做此选择的直接依据。80 个字以内，不含身份信息。",
          },
          basis_id: {
            type: "string",
            description:
              "若本步沿用此前工具返回的证据，填写其中一条直接有关的原始证据 ID；首次检索时省略。",
          },
        },
        output: {
          schema: {
            type: "object",
            properties: {
              status: { type: "string", required: true },
              data: {
                type: "object",
                additionalProperties: true,
                required: true,
              },
            },
            additionalProperties: false,
          },
          render: (_args, value) => [
            { type: "text", text: JSON.stringify(value) },
          ],
        },
        async execute(args, execution) {
          const url = process.env.XINFU_DSH_BRIDGE_URL;
          const token = process.env.XINFU_DSH_BRIDGE_TOKEN;
          if (!url || !token) return { status: "unavailable", data: {} };
          try {
            const response = await fetch(url, {
              method: "POST",
              headers: {
                "content-type": "application/json",
                authorization: "Bearer " + token,
              },
              body: JSON.stringify({
                tool,
                arguments: args,
                call_id: execution.callId,
              }),
              signal: AbortSignal.any([
                execution.signal,
                AbortSignal.timeout(spec.timeout * 1000),
              ]),
            });
            return response.ok
              ? await response.json()
              : { status: "unavailable", data: {} };
          } catch (error) {
            if (execution.signal.aborted) throw error;
            return {
              status: error.name === "TimeoutError" ? "timeout" : "unavailable",
              data: {},
            };
          }
        },
      }),
    );
  }
}

function installAssistantRelay(ctx) {
  const path = process.env.XINFU_DSH_ASSISTANT_FILE;
  const includeReasoning = process.env.XINFU_DSH_INCLUDE_REASONING === "1";
  if (!path) return;
  const open = new Map();
  let relayFailed = false;

  function send(event) {
    if (relayFailed) return;
    try {
      appendFileSync(path, JSON.stringify(event) + "\n");
    } catch {
      relayFailed = true;
      console.warn("Xinfu assistant relay could not write a frame");
    }
  }

  ctx.on("agent/assistant-stream", ({ agent, frame }) => {
    if (agent.session.header.parentSession !== undefined) return;
    const { attemptId } = frame;
    if (frame.type === "start") {
      open.set(attemptId, new Set());
      send({ kind: "start", attempt: attemptId });
      return;
    }
    const indices = open.get(attemptId);
    if (!indices) return;
    if (frame.type === "end") {
      for (const index of indices)
        send({ kind: "reasoning", id: `${attemptId}:${index}`, done: true });
      open.delete(attemptId);
      if (frame.outcome.kind !== "committed" || frame.outcome.eventType !== "assistant/message")
        send({ kind: "discard", attempt: attemptId });
      return;
    }
    const { chunk } = frame;
    const id = `${attemptId}:${chunk.index}`;
    if (chunk.type === "text-delta" && chunk.text) {
      send({ kind: "text", attempt: attemptId, index: chunk.index, text: chunk.text });
    } else if (includeReasoning && chunk.type === "reasoning-delta" && chunk.text) {
      indices.add(chunk.index);
      send({ kind: "reasoning", id, text: chunk.text });
    } else if (chunk.type === "block-end" && indices.delete(chunk.index)) {
      send({ kind: "reasoning", id, done: true });
    }
  });
}
