export function projectDshSteps(events) {
  const steps = new Map();
  for (const { event_type: type, payload, sequence } of events) {
    const id = `model-${payload.turn}-${payload.step}`;
    if (type === "dsh_session") {
      const model = steps.get(id);
      const tool = steps.get(payload.call_id);
      switch (payload.type) {
        case "step/start":
          steps.set(id, { id, kind: "model", status: "running" });
          break;
        case "step/end":
          if (model) model.status = "done";
          break;
        case "llm/retry-started": {
          const current = [...steps.values()].findLast(
            (step) => step.kind === "model" && step.status === "running",
          );
          if (current) current.retrying = true;
          break;
        }
        case "tool/call":
          if (model) {
            model.hasTool = true;
            model.status = "done";
          }
          steps.set(payload.call_id, {
            id: payload.call_id,
            kind: "tool",
            tool: payload.tool,
            status: "running",
            purpose: payload.purpose,
            details: tool?.details,
          });
          break;
        case "tool/result":
          if (tool) tool.status = payload.ok ? "done" : "failed";
          break;
        case "turn/end":
          for (const step of steps.values()) {
            if (step.status === "running")
              step.status = payload.reason === "completed" ? "done" : "failed";
          }
          break;
        default:
          break;
      }
    } else if (type === "tool" && payload.tool) {
      const callId = payload.call_id || `tool-${sequence}`;
      const tool = steps.get(callId);
      if (tool) tool.details = payload;
      else
        steps.set(callId, {
          id: callId,
          kind: "tool",
          tool: payload.tool,
          status: "done",
          details: payload,
        });
    }
  }
  return [...steps.values()];
}

export function toolOutcome(tool, result) {
  if (result?.status !== "ok") return "";
  const data = result.data || {};
  switch (tool) {
    case "xinfu_case":
      return data.linked
        ? "已读取关联病例与表型状态。"
        : "未关联病例";
    case "xinfu_visual": {
      const first = data.top_predictions?.[0];
      if (!first) return "";
      const source = data.fixture ? "归档分析的首位候选" : "首位图像候选";
      return `${source}为${first.label}。`;
    }
    case "xinfu_evidence": {
      const first = data.related?.[0];
      const count = data.citations?.length || data.citation_ids?.length || 0;
      const relationship = first
        ? `${first.subject} → ${first.relation} → ${first.object}`
        : "";
      return (
        [`取得 ${count} 条引用来源`, relationship].filter(Boolean).join("。") +
        "。"
      );
    }
    case "xinfu_phenotype":
      return data.pending
        ? "已提出一项表型供医生核对。"
        : `取得 ${data.suggestions?.length || 0} 项待核对表型。`;
    case "xinfu_report":
      return data.pending
        ? `已纳入 ${data.citation_ids?.length || 0} 条来源，待医生确认生成。`
        : "";
    default:
      return "";
  }
}
