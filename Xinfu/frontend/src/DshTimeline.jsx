import React, { useLayoutEffect, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  CircleAlert,
  LoaderCircle,
  Square,
} from "lucide-react";
import { projectDshSteps, toolOutcome } from "./dshTimeline";

const toolLabels = {
  xinfu_case: "病例",
  xinfu_visual: "本地视觉",
  xinfu_evidence: "医学证据",
  xinfu_phenotype: "表型推理",
  xinfu_report: "病例报告",
};

const runLabels = {
  RUNNING: "正在分析",
  COMPLETED: "执行完成",
  WAITING_CONFIRM: "待医生确认",
  FAILED: "执行未完成",
  CANCELLED: "已取消",
};

const outcomeLabels = {
  not_available: "暂无结果",
  unavailable: "服务未就绪",
  invalid_input: "待补充输入",
  case_required: "待关联病例",
  forbidden: "无读取权限",
  timeout: "已超时",
  approval_pending: "已有待确认事项",
  ranking_pending: "排序进行中",
};

function StepMark({ status }) {
  if (status === "running") return <LoaderCircle size={14} className="spin" />;
  return status === "done" ? <Check size={14} /> : <CircleAlert size={14} />;
}

function ModelThinking({ blocks }) {
  const running = blocks.some((block) => block.running);
  const [expanded, setExpanded] = useState(() => running);
  const body = useRef(null);
  const followTail = useRef(true);
  useLayoutEffect(() => {
    if (expanded && followTail.current && body.current) {
      body.current.scrollTop = body.current.scrollHeight;
    }
  }, [blocks, expanded]);

  return (
    <details
      className="dsh-thinking"
      open={expanded}
      onToggle={(event) => setExpanded(event.currentTarget.open)}
    >
      <summary>
        {running && <LoaderCircle size={14} className="spin" />}
        <span>{running ? "模型思考中" : "模型思考"}</span>
        <ChevronDown size={14} />
      </summary>
      <div
        className="dsh-thinking-body"
        ref={body}
        onScroll={(event) => {
          const el = event.currentTarget;
          followTail.current =
            el.scrollHeight - el.clientHeight - el.scrollTop < 20;
        }}
      >
        {blocks.map((block) => (
          <p key={block.id}>{block.text}</p>
        ))}
      </div>
    </details>
  );
}

export default function DshTimeline({ run, onStop, onCitation }) {
  if (!run?.run_id?.startsWith("DSH_")) return null;
  const running = run.status === "RUNNING";
  const steps = projectDshSteps(run.events || []);
  const status = running
    ? "running"
    : run.status === "FAILED"
      ? "failed"
      : "done";

  return (
    <div className="dsh-timeline">
      <div className="dsh-timeline-heading">
        <StepMark status={status} />
        <strong role="status">{runLabels[run.status] || "工作流状态"}</strong>
        {running && onStop && (
          <button type="button" onClick={onStop} aria-label="停止等待">
            <Square size={12} />
          </button>
        )}
      </div>
      {run.reasoning?.length > 0 && <ModelThinking blocks={run.reasoning} />}
      <details
        className="clinical-trace"
        open={running || undefined}
        key={running ? "live" : "record"}
      >
        <summary>
          <span>执行步骤</span>
          <ChevronDown size={14} />
        </summary>
        <ol className="dsh-timeline-steps">
          {steps.map((step) => {
            const active = step.status === "running";
            const resultStatus = step.details?.result?.status;
            const stepStatus = active
              ? "running"
              : resultStatus && resultStatus !== "ok"
                ? "failed"
                : step.status;
            const label =
              step.kind === "model"
                ? active
                  ? step.retrying
                    ? "模型正在重试"
                    : "分析当前资料"
                  : stepStatus === "failed"
                    ? "模型分析未完成"
                    : step.hasTool
                      ? "已选择要调用的工具"
                      : "已整理结果"
                : toolLabels[step.tool] || "处理资料";
            const state = active
              ? "运行中"
              : outcomeLabels[resultStatus] ||
                (stepStatus === "failed" ? "未完成" : "完成");
            const purpose = step.purpose || step.details?.decision?.purpose;
            const basis = step.details?.decision?.basis;
            const outcome = toolOutcome(step.tool, step.details?.result);
            const heading = (
              <>
                <StepMark status={stepStatus} />
                <span>{label}</span>
                {step.kind === "tool" && <small>{state}</small>}
              </>
            );
            return (
              <li key={step.id} data-state={stepStatus}>
                <div className="dsh-step-heading">{heading}</div>
                {(purpose || outcome || basis) && (
                  <dl className="dsh-decision">
                    {purpose && (
                      <div>
                        <dt>本步目的</dt>
                        <dd>{purpose}</dd>
                      </div>
                    )}
                    {basis && (
                      <div>
                        <dt>沿用证据</dt>
                        <dd>
                          {basis.workbench_url && onCitation ? (
                            <button
                              type="button"
                              title={basis.title}
                              onClick={() => onCitation(basis.workbench_url)}
                            >
                              {basis.title || "查看证据"}
                            </button>
                          ) : (
                            <span>{basis.title || "引用资料"}</span>
                          )}
                        </dd>
                      </div>
                    )}
                    {outcome && (
                      <div>
                        <dt>本步发现</dt>
                        <dd>{outcome}</dd>
                      </div>
                    )}
                  </dl>
                )}
              </li>
            );
          })}
          {!steps.length && running && (
            <li className="dsh-step-heading">
              <LoaderCircle size={14} className="spin" />
              正在启动会话
            </li>
          )}
        </ol>
      </details>
    </div>
  );
}
