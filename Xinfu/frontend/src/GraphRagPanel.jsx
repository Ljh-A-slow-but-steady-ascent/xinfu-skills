import React, { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  GitBranch,
  LoaderCircle,
  Search,
} from "lucide-react";
import { fetchBlob, followAgentRun, request } from "./api";
import DshTimeline from "./DshTimeline";
import { LocalCitationLink } from "./PublishedCitation";
import Markdown from "./RichMarkdown";
import { createReplyPacer } from "./replyPacing";

function SourceLink({ url, label = "查看原文" }) {
  if (!/^https?:\/\//i.test(url || "")) return null;
  return (
    <a href={url} target="_blank" rel="noreferrer">
      {label}
      <ArrowUpRight size={13} />
    </a>
  );
}

function Figure({ url, token }) {
  const [image, setImage] = useState("");
  useEffect(() => {
    let active = true,
      objectUrl;
    setImage("");
    fetchBlob(url, token)
      .then((blob) => {
        if (active) {
          objectUrl = URL.createObjectURL(blob);
          setImage(objectUrl);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url, token]);
  return image ? (
    <img src={image} alt="文献图版" style={{ maxWidth: "100%" }} />
  ) : null;
}

function Step({ step, evidence, openEntity }) {
  return (
    <div className="kg-rag-step">
      <div className="kg-rag-triple">
        <button type="button" onClick={() => openEntity(step.subject.id)}>
          {step.subject.display_name}
        </button>
        <span>
          {step.label}
          <ArrowRight size={13} />
        </span>
        <button type="button" onClick={() => openEntity(step.object.id)}>
          {step.object.display_name}
        </button>
      </div>
      <details>
        <summary>{evidence?.title || "关系出处"}</summary>
        {evidence?.origin && <p className="kg-subtle">{evidence.origin}</p>}
        {step.frequency && <p>注释频率 {step.frequency}</p>}
        {evidence?.summary && <p>{evidence.summary}</p>}
        {evidence?.quote && <blockquote lang="en">{evidence.quote}</blockquote>}
        <p className="kg-subtle">
          {[evidence?.citation?.section, evidence?.citation?.version].filter(Boolean).join(" · ")}
        </p>
        <SourceLink url={evidence?.source} />
      </details>
    </div>
  );
}

export default function GraphRagPanel({
  token,
  center,
  caseId,
  openEntity,
  caseRequest,
  photoMaterialId,
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [run, setRun] = useState(null);
  const [answerText, setAnswerText] = useState("");
  const inFlight = useRef(null);
  const lastCaseRequest = useRef(0);
  const activeId = center?.id || "";

  useEffect(() => {
    setRun(null);
    setResult(null);
    setLoading(false);
    return () => inFlight.current?.abort();
  }, [token, activeId, caseId, photoMaterialId]);

  async function search(question, intent = "public") {
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    setLoading(true);
    setError("");
    setRun(null);
    setResult(null);
    setAnswerText("");
    const pacer = createReplyPacer(setAnswerText, controller.signal);

    try {
      const data = await request(
        "/v1/knowledge/agentic-evidence",
        {
          method: "POST",
          signal: controller.signal,
          body: JSON.stringify({
            query: intent === "public" ? question.trim() : "",
            entity_ids: activeId ? [activeId] : [],
            intent,
            ...(intent !== "public"
              ? { case_id: caseId, use_confirmed_clues: true }
              : {}),
            ...(intent === "case" && photoMaterialId ? { photo_material_id: photoMaterialId } : {}),
          }),
        },
        token,
      );
      const update = (snapshot) => {
        if (controller.signal.aborted) return;
        setRun(snapshot);
        if (snapshot.status === "RUNNING") pacer.offer(snapshot.assistant_text || "");
      };
      let finished = await followAgentRun(
        data.run_id,
        token,
        controller.signal,
        update,
      );
      const cutoff = Date.now() + 195000;
      while (!finished && !controller.signal.aborted && Date.now() < cutoff) {
        const snapshot = await request(
          `/v1/agent/runs/${data.run_id}`,
          { signal: controller.signal },
          token,
        );
        update(snapshot);
        if (snapshot.status !== "RUNNING") finished = snapshot;
        else await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      if (controller.signal.aborted) return;
      if (!finished) throw new Error("等待检索结果超时");
      if (
        finished.status === "COMPLETED" &&
        finished.result?.clinical?.public_evidence
      ) {
        setResult(finished.result.clinical.public_evidence);
        await pacer.finish(finished.result.clinical.public_evidence.answer?.text || "");
      } else {
        setAnswerText("");
        setError(finished.message);
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        setAnswerText("");
        setError(error.message);
      }
    } finally {
      pacer.dispose();
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    if (!caseRequest || !activeId || !caseId || lastCaseRequest.current === caseRequest) return;
    lastCaseRequest.current = caseRequest;
    setOpen(true);
    search("", "case");
  }, [caseRequest, activeId, caseId]);

  function toggle() {
    if (open) {
      inFlight.current?.abort();
      setLoading(false);
      setOpen(false);
      return;
    }
    setOpen(true);
    if (activeId && !result) search("");
  }

  const sources = Object.fromEntries(
    (result?.graph_evidence || []).map((item) => [item.id, item]),
  );
  const paths = result?.paths || [];
  const literature = result?.literature || [];

  return (
    <section aria-label="图谱与文献联合检索" className="kb-panel kg-rag">
      <div className="kg-row-heading">
        <h3>
          <GitBranch size={17} />
          图谱与文献联合检索
        </h3>
        <button type="button" aria-expanded={open} onClick={toggle}>
          {open ? "收起" : "查看依据"}
        </button>
      </div>
      {open && (
        <>
          <form
            className="kg-search"
            onSubmit={(event) => {
              event.preventDefault();
              search(query);
            }}
          >
            <Search size={17} />
            <input
              value={query}
              maxLength={500}
              aria-label="联合检索问题"
              onChange={(event) => setQuery(event.target.value)}
              placeholder="例如 BCC 与皮肤光敏有什么关系？"
            />
            <button
              type="submit"
              disabled={loading || (!query.trim() && !activeId)}
            >
              查找依据
            </button>
          </form>
          {caseId && (
            <div className="kg-case-actions">
              <button
                type="button"
                onClick={() => search("", "case")}
                disabled={loading}
              >
                使用本次就诊的已确认表型查找依据
              </button>
            </div>
          )}
          {run && (loading ? <DshTimeline run={run} /> : <details className="enc-process"><summary>查看生成过程</summary><DshTimeline run={run} /></details>)}
          {loading && !run && (
            <div className="kg-inline" role="status">
              <LoaderCircle size={16} className="spin" />
              正在查找关系与文献…
            </div>
          )}
          {error && (
            <p className="kg-error" role="alert">
              {error}
            </p>
          )}
          {answerText && <section className="kg-rag-answer" aria-label="证据综述">
            <h4>证据综述</h4>
            <Markdown token={token}>{answerText}</Markdown>
            {result?.answer?.references.length > 0 && <ol className="kg-rag-answer-sources" aria-label="综述引用">
              {result.answer.references.map(ref => <li key={ref.number}>
                <LocalCitationLink href={"/#knowledge?" + new URLSearchParams({chunk:ref.chunk_id,index:ref.index_version})}>
                  [{ref.number}] {ref.title}
                </LocalCitationLink>
              </li>)}
            </ol>}
          </section>}
          {result?.answer_unavailable && <p role="status">证据综述暂未生成，可查看下方原文。</p>}
          {result && (
            <>
              {result.entities.length > 0 && (
                <div className="kg-rag-entities">
                  <strong>识别到的条目</strong>
                  {result.entities.map((item) => (
                    <button
                      type="button"
                      onClick={() => openEntity(item.id)}
                      key={item.id}
                    >
                      {item.display_name}
                    </button>
                  ))}
                </div>
              )}
              <div className="kg-rag-columns">
                <div className="kg-rag-paths">
                  <h4>
                    <GitBranch size={15} />
                    关系路径
                  </h4>
                  {paths.length ? (
                    paths.map((path) => (
                      <div
                        className="kg-rag-path"
                        key={path.steps.map((step) => step.id).join("/")}
                      >
                        {path.steps.length > 1 && (
                          <small>
                            经{" "}
                            {path.steps[0].subject.id === path.nodes[1]
                              ? path.steps[0].subject.display_name
                              : path.steps[0].object.display_name}{" "}
                            关联
                          </small>
                        )}
                        {path.steps.map((step) => (
                          <Step
                            key={step.id}
                            step={step}
                            evidence={sources[step.citation_id]}
                            openEntity={openEntity}
                          />
                        ))}
                      </div>
                    ))
                  ) : (
                    <p className="kg-subtle">本次查询没有匹配的图谱关系。</p>
                  )}
                </div>
                <div className="kg-rag-literature">
                  <h4>
                    <BookOpen size={15} />
                    相关资料
                  </h4>
                  {literature.length ? (
                    literature.map((item) => (
                      <article key={item.id}>
                        <strong>{item.title}</strong>
                        {item.modality && (
                          <small>
                            {" "}
                            ·{" "}
                            {
                              {
                                text: "正文",
                                table: "表格",
                                equation: "公式",
                                image: "图版",
                              }[item.modality]
                            }
                          </small>
                        )}
                        {item.asset_url && (
                          <Figure url={item.asset_url} token={token} />
                        )}
                        <p className="kg-subtle">
                          {[item.citation?.section, item.citation?.page]
                            .filter(Boolean)
                            .join(" · ")}
                        </p>
                        {item.table_rows?.length ? (
                          <div className="kg-public-table">
                            <table>
                              <tbody>
                                {item.table_rows.map((row, i) => (
                                  <tr key={i}>
                                    {row.map((cell, j) => (
                                      <td key={j}>{cell}</td>
                                    ))}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ) : item.modality === "equation" ? (
                          <pre>{item.content}</pre>
                        ) : (
                          <p>
                            {item.quote ||
                              (item.content.length > 300
                                ? item.content.slice(0, 300) + "…"
                                : item.content)}
                          </p>
                        )}
                        {item.workbench_url && (
                          <LocalCitationLink href={item.workbench_url}>
                            查看引用片段
                          </LocalCitationLink>
                        )}
                        <SourceLink url={item.source} />
                      </article>
                    ))
                  ) : (
                    <p className="kg-subtle">本次查询没有匹配的文献片段。</p>
                  )}
                </div>
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
