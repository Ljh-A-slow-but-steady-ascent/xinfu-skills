import React, { useEffect, useState } from "react";
import { ArrowUpRight, ClipboardList, LoaderCircle, UserPlus } from "lucide-react";
import OutpatientEditor from "./OutpatientEditor";
import { request } from "./api";

export const STATUS = { present: "已确认有", absent: "明确无", pending: "待核对" };
const EMPTY_CASE = { name: "", sex: "女", age: "", outpatient_no: "", chief_complaint: "", medical_history: "", lesion_site: "" };

function CasePicker({ token, attach }) {
  const [cases, setCases] = useState(null);
  const [selected, setSelected] = useState("");
  const [form, setForm] = useState(null);
  const [error, setError] = useState("");

  async function listCases() {
    setError("");
    try { setCases(await request("/v1/cases", {}, token)); } catch (error) { setError(error.message); }
  }

  return <div className="kg-case-picker">
    <button type="button" onClick={listCases}><ClipboardList size={15} />选择病例</button>
    <button type="button" onClick={() => setForm(current => current ? null : {...EMPTY_CASE})}><UserPlus size={15}/>新建病例</button>
    {cases && <form onSubmit={(event) => { event.preventDefault(); attach(selected); }} className="kg-case-select">
      <label>本账号的病例<select value={selected} required onChange={(event) => setSelected(event.target.value)}>
        <option value="">请选择</option>
        {cases.map((row) => <option value={row.case_id} key={row.case_id}>{row.patient_name || row.case_id} · {row.case_id}</option>)}
      </select></label>
      <button type="submit" disabled={!selected}>关联病例</button>
      {!cases.length && <p>请先新建病例。</p>}
    </form>}
    {form && <OutpatientEditor initial={form} token={token} onCancel={() => setForm(null)}
      submitLabel="创建并关联" onSaved={record => attach(record.case_id)} />}
    {error && <p className="kg-error" role="alert">{error}</p>}
  </div>;
}

function ObservationControls({ feature, saved, onConfirm, disabled }) {
  return <div className="kg-observation">
    <div><strong>{feature.label}</strong><small>{feature.hpo_id}</small></div>
    {feature.source_text && <p className="kg-excerpt">“{feature.source_text}”</p>}
    {feature.question && <p>{feature.question}</p>}
    {feature.basis && <details className="kg-observation-basis">
      <summary>区分依据</summary>
      <ul>{Object.entries(feature.basis).map(([name, frequency]) => <li key={name}>{name} · {frequency}</li>)}</ul>
    </details>}
    <div className="kg-status-buttons">{Object.entries(STATUS).map(([status, title]) =>
      <button type="button" key={status} data-status={status} aria-pressed={saved?.status === status}
        disabled={disabled} onClick={() => onConfirm(feature, status)}>{title}</button>)}</div>
  </div>;
}

function RankingResults({ job, openEntity }) {
  const [scope, setScope] = useState("skin");
  if (!job?.result) return null;
  const result = job.result;
  const results = scope === "skin" ? result.skin_candidates : result.candidates;
  return <div className="kg-ranking">
    <div className="kg-row-heading"><h4>表型排序</h4><span>{result.algorithm} {result.algorithm_version} · 评估 {result.evaluated_diseases.toLocaleString()} 个病种</span></div>
    <div className="kg-button-group" aria-label="排序显示范围">
      <button type="button" aria-pressed={scope === "skin"} onClick={() => setScope("skin")}>皮肤相关</button>
      <button type="button" aria-pressed={scope === "all"} onClick={() => setScope("all")}>全库前列</button>
    </div>
    {results.length ? <ol className="kg-results">{results.map((item) => <li key={item.id}>
      <details><summary><span className="kg-result-rank">#{item.rank}</span><strong>{item.name}</strong><span>{item.score.toLocaleString("zh-CN", { style: "percent", maximumFractionDigits: 4 })}</span></summary>
        <ul>{item.factors.map((factor) => <li key={factor.hpo_id} className="kg-factor">
          <span>{factor.label}（{STATUS[factor.status]}）</span><b>{factor.likelihood_ratio > 1 ? "支持" : factor.likelihood_ratio < 1 ? "抵触" : "中性"} · LR {Number(factor.likelihood_ratio.toPrecision(3))}</b>
        </li>)}</ul>
        <button type="button" onClick={() => openEntity(item.id)}>查看条目<ArrowUpRight size={13} /></button>
      </details>
    </li>)}</ol> : <p className="kg-subtle">暂无皮肤相关条目</p>}
  </div>;
}

export default function GraphCasePanel({ token, context, selectedFeature, evidenceById, attachCase, openEntity, onObservationState, onCaseWrite }) {
  const caseId = context.caseId;
  const [state, setState] = useState(null);
  const [suggestions, setSuggestions] = useState(null);
  const [archived, setArchived] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const root = `/v1/cases/${encodeURIComponent(caseId || "")}`;

  useEffect(() => {
    let active = true;
    setState(null);
    setError("");
    setNotice("");
    if (caseId) request(`${root}/phenotypes`, {}, token).then((value) => {
      if (active) setState(value);
    }).catch((error) => { if (active) setError(error.message); });
    return () => { active = false; };
  }, [caseId, root, token]);

  useEffect(() => {
    let active = true;
    setArchived(null);
    if (caseId && context.jobId) request(`${root}/phenotype-rankings/${encodeURIComponent(context.jobId)}`, {}, token)
      .then((value) => { if (active) setArchived(value); })
      .catch((error) => { if (active) setError(error.message); });
    return () => { active = false; };
  }, [caseId, context.jobId, root, token]);

  useEffect(() => {
    let active = true;
    if (caseId && state?.case_id === caseId) {
      const params = new URLSearchParams({ proposed_id: context.suggestedId || "", excerpt_ref: context.excerptRef || "" });
      request(`${root}/phenotypes/suggestions?${params}`, {}, token)
        .then((value) => { if (active) setSuggestions({ ...value, caseId, snapshot: state.snapshot }); })
        .catch((error) => { if (active) setError(error.message); });
    }
    return () => { active = false; };
  }, [caseId, root, state?.snapshot, state?.job?.status, token, context.suggestedId, context.excerptRef]);

  useEffect(() => {
    onObservationState(state && state.case_id === caseId ? state.observations : []);
  }, [state, caseId, onObservationState]);

  useEffect(() => {
    if (!["QUEUED", "RUNNING"].includes(state?.job?.status)) return undefined;
    let active = true;
    const timer = window.setTimeout(() => request(`${root}/phenotypes`, {}, token)
      .then((value) => {
        if (!active) return;
        setState(value);
        if (value.job?.status === "COMPLETED") onCaseWrite?.();
      })
      .catch((error) => { if (active) setError(error.message); }), 1100);
    return () => { active = false; window.clearTimeout(timer); };
  }, [state, root, token, onCaseWrite]);

  async function confirm(feature, status) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await request(`${root}/phenotypes/${encodeURIComponent(feature.hpo_id)}`, {
        method: "PUT", body: JSON.stringify({ status, source_type: feature.source_type || "graph",
          source_text: feature.source_text || "", evidence_id: feature.evidence_id || evidenceById[feature.hpo_id] || "",
          ranking_job_id: feature.ranking_job_id }),
      }, token);
      onCaseWrite?.(); setState(next);
      setNotice(`${feature.label} · ${STATUS[status]}`);
    } catch (error) {
      setError(error.message);
      if (error.status === 409) {
        try { setState(await request(`${root}/phenotypes`, {}, token)); }
        catch (refreshError) { setError(refreshError.message); }
      }
    }
    finally { setBusy(false); }
  }

  async function rank(retry = false) {
    setBusy(true);
    setError("");
    try {
      await request(`${root}/phenotype-rankings?retry=${retry}`, { method: "POST" }, token);
      setState(await request(`${root}/phenotypes`, {}, token));
    } catch (error) { setError(error.message); }
    finally { setBusy(false); }
  }

  const observations = state?.observations || [];
  const byId = Object.fromEntries(observations.map((item) => [item.hpo_id, item]));
  const current = suggestions?.caseId === caseId && suggestions?.snapshot === state?.snapshot ? suggestions : null;
  const history = current?.suggestions || [];
  const selected = selectedFeature && {
    ...selectedFeature,
    ...(byId[selectedFeature.hpo_id] || history.find((item) => item.hpo_id === selectedFeature.hpo_id)),
    evidence_id: byId[selectedFeature.hpo_id]?.evidence_id || selectedFeature.evidence_id,
  };
  const job = context.jobId ? archived : state?.job;
  const shown = new Set([selected?.hpo_id, ...history.map((item) => item.hpo_id)]);

  return <section className="kb-panel kg-case" aria-label="病例表型">
    <div className="kg-row-heading"><h3><ClipboardList size={17} />病例表型</h3>{caseId && <span>{caseId}</span>}</div>
    {caseId ? <>
      {error && <p className="kg-error" role="alert">{error}</p>}
      {!state ? !error && <p className="kg-subtle">正在读取病例…</p> : <>
        {notice && <p className="kg-notice" role="status">{notice}</p>}
        {selected && <ObservationControls key={selected.hpo_id} feature={selected} saved={byId[selected.hpo_id]} onConfirm={confirm} disabled={busy} />}
        {history.some((item) => item.hpo_id !== selected?.hpo_id) && <div><h4>主诉与病史中的待核对表型</h4>
          {history.filter((item) => item.hpo_id !== selected?.hpo_id).map((item) =>
            <ObservationControls key={item.hpo_id} feature={item} saved={byId[item.hpo_id]} onConfirm={confirm} disabled={busy} />)}
        </div>}
        {observations.filter((item) => !shown.has(item.hpo_id)).length > 0 && <div><h4>病例已记录</h4>
          {observations.filter((item) => !shown.has(item.hpo_id)).map((item) => <ObservationControls
            key={item.hpo_id} feature={item} saved={item} onConfirm={confirm} disabled={busy} />)}
        </div>}
        {context.jobId && <span className="kg-observed">历史排序</span>}
        {job?.status === "FAILED" && <p className="kg-error" role="alert">排序未完成。</p>}
        {["QUEUED", "RUNNING"].includes(job?.status) && <p className="kg-inline" role="status"><LoaderCircle className="spin" size={15} />正在排序病例表型…</p>}
        <RankingResults job={job} openEntity={openEntity} />
        {state.rank_prompt && <span role="status">{!observations.some(item => item.status !== "pending") ? "待核对表型" : "排序暂不可用"}</span>}
        <div className="kg-case-actions">
          {state.rank_ready && (!state.job || ["FAILED", "SUPERSEDED"].includes(state.job.status)) &&
            <button type="button" onClick={() => rank(Boolean(state.job))} disabled={busy}>{state.job ? "重试排序" : "开始排序"}</button>}
          <button type="button" onClick={() => attachCase("")}>切换病例</button>
        </div>
      </>}
    </> : <>
      {selectedFeature && <div className="kg-observation">
        <div><strong>{selectedFeature.label}</strong><small>{selectedFeature.hpo_id}</small></div>
        {selectedFeature.question && <p>{selectedFeature.question}</p>}
      </div>}
      <CasePicker token={token} attach={attachCase} />
    </>}
  </section>;
}
