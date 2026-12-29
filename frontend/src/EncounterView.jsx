import React, { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ArrowRight, Check, ChevronRight, CircleAlert, FileScan, GitBranch, Image, History, LoaderCircle, PanelLeftClose, PanelLeftOpen, Plus, Route, Upload, X } from "lucide-react";
import { fetchBlob, followAgentRun, request } from "./api";
import OutpatientEditor, { VisitSummary } from "./OutpatientEditor";
import { LocalImage, UploadFileField, uploadMaterial } from "./MaterialUpload";
import DshTimeline from "./DshTimeline";
import ClinicalDesign from "./ClinicalDesign";
import { EncounterHeader, EncounterOverview, EncounterTabs } from "./EncounterChrome";
import "./encounter.css";

const CaseAssistant = lazy(() => import("./CaseAssistant"));
const EncounterAssistant = lazy(() => import("./CaseAssistant").then(module => ({default:module.EncounterAssistant})));
const KnowledgeGraph = lazy(() => import("./KnowledgeGraph"));
const STATUS = { present:"已确认有", absent:"明确无", pending:"待核对" };
const EVENTS = { launch:"打开院内就诊", material:"归档材料", ocr:"提取扫描件", ocr_confirmed:"医生确认病史",
  phenotype:"更新临床表型", receipt:"接收提交回执",
  ocr_failed:"提取可重试", visual_run:"分析皮损照片",
  measurements:"更新皮损测量", note:"保存门诊病历", assistant_edit:"更新门诊病历" };
const KINDS = {scan:"扫描件", photo:"皮损照片", markdown:"历史 Markdown"};
const time = value => value ? new Date(value.endsWith("Z") ? value : value + "Z").toLocaleString("zh-CN", {month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit"}) : "";
const diseaseName = item => ({BCC:"基底细胞癌", MEL:"黑色素瘤", ACK:"日光性角化病", NEV:"色素痣", SEK:"脂溢性角化病", SCC:"皮肤鳞状细胞癌"}[item?.raw_label] || item?.label);

function assistantPlacement() {
  return window.matchMedia("(min-width: 1181px)").matches ? "dock" : "float";
}

function Process({ title = "查看生成过程", children }) {
  return <details className="enc-process"><summary><Route size={15}/>{title}</summary>{children}</details>;
}

function UploadForm({ path, token, materials, onSaved, onCancel }) {
  const [kind, setKind] = useState("scan");
  const [lesion, setLesion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event) {
    event.preventDefault();
    setError(""); setBusy(true);
    try { onSaved(await uploadMaterial(path, event.currentTarget, token)); }
    catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }
  const lesions = [...new Map(materials.filter(item => item.kind === "photo").map(item => [
    item.metadata.lesion_id || item.id, item
  ])).values()];
  return <form className="enc-form enc-card" onSubmit={submit}>
    <label>材料类型<select name="kind" value={kind} onChange={e => setKind(e.target.value)}>{Object.entries(KINDS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    <UploadFileField key={kind} label="原始文件" accept={{photo:"image/png,image/jpeg",scan:"application/pdf,image/png,image/jpeg",markdown:".md,.markdown,.txt"}[kind]}/>
    {kind === "photo" && <>{lesions.length > 0 && <label>关联皮损<select name="lesion_id" value={lesion} onChange={event => setLesion(event.target.value)}>
      <option value="">记录一处新皮损</option>{lesions.map((item, index) => <option key={item.id} value={item.metadata.lesion_id || item.id}>
        {item.metadata.site || "皮损 " + (index + 1)} · {item.filename}</option>)}</select></label>}
      {!lesion && <MeasurementsFields/>}</>}
    {error && <p className="enc-error" role="alert">{error}</p>}
    <footer><button type="button" onClick={onCancel}>取消</button><button className="enc-primary" disabled={busy}><Upload size={15}/>{busy ? "正在归档…" : "归档到本次就诊"}</button></footer>
  </form>;
}

function MeasurementsFields({ value = {} }) {
  return <div className="enc-measurements">
    <label>部位<input name="site" maxLength={120} defaultValue={value.site || ""}/></label>
    <label>长径（mm）<input name="long_mm" type="number" min=".01" max="200" step="any" defaultValue={value.long_mm ?? ""}/></label>
    <label>短径（mm）<input name="short_mm" type="number" min=".01" max="200" step="any" defaultValue={value.short_mm ?? ""}/></label>
  </div>;
}

function PhenotypePicker({ token, onConfirm, disabled }) {
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState([]);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  useEffect(() => {
    if (query.trim().length < 2 || selected) return;
    const controller = new AbortController();
    const timeout = setTimeout(() => request("/v1/knowledge/graph/entities?" + new URLSearchParams({query, kind:"phenotype", limit:6}),
      {signal:controller.signal}, token).then(result => setMatches(result.items || []))
      .catch(err => { if (!controller.signal.aborted) setError(err.message); }), 200);
    return () => { controller.abort(); clearTimeout(timeout); };
  }, [query, selected, token]);
  return <div className="enc-picker">
    <label>查找表型<input value={query} onChange={e => { setQuery(e.target.value); setSelected(null); setMatches([]); setError(""); }} placeholder="输入名称或 HPO 编号"/></label>
    {!selected && matches.map(item => <button key={item.id} onClick={() => { setSelected(item); setQuery(item.name); }}>{item.name} <small>{item.id}</small></button>)}
    {selected && <button className="enc-primary" disabled={disabled} onClick={async () => {
      if (await onConfirm(selected.id, "present")) { setSelected(null); setQuery(""); setMatches([]); }
    }}><Check size={14}/>确认有此表型</button>}
    {error && <p role="alert" className="enc-error">{error}</p>}
  </div>;
}

function RankingChanges({ rankings, showGraph, onInput, loading }) {
  if (!rankings.length) return null;
  const [latest, previous] = rankings;
  const list = entry => entry?.result.skin_candidates?.length ? entry.result.skin_candidates : entry?.result.candidates || [];
  const current = list(latest);
  const past = list(previous);
  const ids = [...new Set([...current.map(i => i.id), ...past.map(i => i.id)])];
  const before = new Map(past.map(item => [item.id, item]));
  const after = new Map(current.map(item => [item.id, item]));
  return <section className="enc-card" aria-busy={loading}><h3>排序结果对比</h3>
    <table className="enc-ranking"><thead><tr><th>疾病</th>{previous && <th>前次排名</th>}<th>本次排名</th></tr></thead>
    <tbody>{ids.map(id => {
      const a = before.get(id), b = after.get(id);
      const change = previous && a?.rank !== b?.rank;
      const delta = a && b ? a.rank - b.rank : 0;
      return <tr key={id} className={change ? "changed" : ""}><td><button className="enc-link" onClick={() => showGraph(id)}>{b?.name || a?.name}</button></td>
        {previous && <td>{a?.rank ?? "—"}</td>}
        <td>{b?.rank ?? "—"}{change && <span className="enc-rank-movement">
          {!a ? "新进入" : !b ? "移出当前列表" : delta > 0 ? `上升 ${delta} 位` : `下降 ${-delta} 位`}
        </span>}</td></tr>;
    })}</tbody></table>
    <Process title="查看排序依据">{rankings.map((entry, index) => <div className="enc-trace" key={entry.job_id}>
      <strong>{index ? "前次排序" : "本次排序"}</strong>
      <ul>{(entry.input.observations || []).map(obs => <li key={obs.hpo_id}><button className="enc-link" onClick={() => onInput(obs.hpo_id)}>{obs.label} · {STATUS[obs.status]}</button></li>)}</ul>
    </div>)}</Process>
  </section>;
}

function RunDetails({ id, token }) {
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    request("/v1/agent/runs/" + id, {signal:controller.signal}, token).then(setRun)
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [id, token, retry]);
  return error ? <p role="alert" className="enc-error">{error} <button onClick={() => setRetry(n => n + 1)}>重试</button></p> :
    run ? <DshTimeline run={run} /> : <p role="status">读取执行记录…</p>;
}

function OriginalText({ url, token }) {
  const [text, setText] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    fetchBlob(url, token).then(blob => blob.text()).then(value => { if (active) setText(value); })
      .catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [url, token]);
  return error ? <p className="enc-error" role="alert">{error}</p> : <pre className="enc-original-text">{text ?? "读取原文…"}</pre>;
}

export default function EncounterView({ id, token, initialTab, initialMaterial, initialAssistant, onOpen }) {
  const path = "/v1/encounters/" + encodeURIComponent(id);
  const [data, setData] = useState(null);
  const [tab, setTab] = useState(["note","materials","phenotypes"].includes(initialTab) ? initialTab : "note");
  const [selectedMaterial, setMaterial] = useState(initialMaterial || "");
  const [timelineOpen, setTimelineOpen] = useState(false);
  const [timelineWidth, setTimelineWidth] = useState(236);
  const [timelineSelection, setTimelineSelection] = useState("");
  const timelineDrag = useRef(null);
  const encounterHeader = useRef(null);
  const [headerHeight, setHeaderHeight] = useState(118);
  const [selectedLine, setLine] = useState(null);
  const [chosenCandidate, setCandidate] = useState("");
  const [selectedFeature, setFeature] = useState("");
  const [panel, setPanel] = useState("");
  const [assistant, setAssistant] = useState(() => initialAssistant ? {open:true, placement:assistantPlacement()} : null);
  const [graph, setGraph] = useState(null);
  const [focus, setFocus] = useState(false);
  const [editing, setEditing] = useState("");
  const [upload, setUpload] = useState(false);
  const [measuring, setMeasuring] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [receipt, setReceipt] = useState(null);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [rankState, setRankState] = useState(null);
  const [phenotypeAdvice, setPhenotypeAdvice] = useState(null);
  const [visualRun, setVisualRun] = useState(null);
  const center = useRef(null), panelScroll = useRef(null), runRequest = useRef(null), requestId = useRef(0), graphTrigger = useRef(0), graphHistory = useRef([]);
  const assistantTrigger = useRef(null);

  async function refresh() {
    const seq = ++requestId.current;
    const next = await request(path, {}, token);
    if (seq === requestId.current) setData(next);
    return next;
  }
  useEffect(() => {
    refresh().catch(err => setError(err.message));
    return () => { requestId.current++; runRequest.current?.abort(); };
  }, [path, token]);
  const visibleEncounter = Boolean(data && data.workspace_visible !== false);
  useEffect(() => {
    const header = encounterHeader.current;
    if (!header) return;
    const observer = new ResizeObserver(() => setHeaderHeight(header.offsetHeight));
    observer.observe(header);
    return () => observer.disconnect();
  }, [visibleEncounter]);

  useEffect(() => {
    if (tab !== "phenotypes") return;
    const controller = new AbortController();
    let timer;
    async function check() {
      try {
        const state = await request("/v1/cases/" + id + "/phenotypes", {signal:controller.signal}, token);
        if (controller.signal.aborted) return;
        setRankState(state);
        if (["QUEUED","RUNNING"].includes(state.job?.status)) timer = setTimeout(check, 1250);
        else if (state.job?.status === "COMPLETED") await refresh();
      } catch (err) { if (!controller.signal.aborted) setError(err.message); }
    }
    check();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [tab, token, id, data?.note_version, (data?.observations || []).map(obs => obs.hpo_id + obs.status).join(), rankState?.job?.job_id]);

  const completedRank = rankState?.job?.status === "COMPLETED" ? rankState.job.job_id : null;
  const encounterVersion = data?.version;
  useEffect(() => {
    if (!visibleEncounter || tab !== "phenotypes") return;
    const controller = new AbortController();
    request(`/v1/cases/${id}/phenotypes/suggestions`, {signal:controller.signal}, token)
      .then(result => {
        if (!controller.signal.aborted) {
          setPhenotypeAdvice({version:encounterVersion, job:completedRank, ...result});
        }
      })
      .catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [id, tab, token, visibleEncounter, encounterVersion, completedRank]);

  function changeTab(next) {
    setTab(next); setEditing(false); setUpload(false); setMeasuring(false);
    center.current?.scrollTo({top:0});
  }

  async function act(label, callback, message) {
    setError(""); setNotice(""); setBusy(label);
    try {
      const result = await callback();
      await refresh();
      if (message) setNotice(message);
      return result || true;
    } catch (err) {
      setError(err.message);
      if (err.status === 409) await refresh().catch(() => {});
      return null;
    } finally { setBusy(""); }
  }

  function openMaterial(materialId) {
    changeTab("materials"); setMaterial(materialId); setPanel(""); setLine(null); setCandidate("");
  }

  function openLine(materialId, line) {
    changeTab("materials"); setMaterial(materialId); setLine(line); setPanel("source");
    requestAnimationFrame(() => {
      panelScroll.current?.scrollTo({top:0});
      if (window.innerWidth <= 1180) panelScroll.current?.scrollIntoView({block:"start"});
    });
  }

  function showGraph(entityId, {fromHistory = false, sourceFeature = "", candidate} = {}) {
    if (!entityId) return;
    const trigger = fromHistory ? ++graphTrigger.current : 0;
    if (graph && graph.entityId !== entityId) graphHistory.current.push(graph);
    setGraph({
      ...(graph?.entityId === entityId ? graph : {}),
      entityId, caseId:id, ...(sourceFeature ? {nodeId:sourceFeature} : {}),
      candidateId:candidate?.entity_id || "",
      candidateLabel:candidate ? diseaseName(candidate) : "",
      photoMaterialId:tab === "materials" && current?.kind === "photo" ? current.id : "",
      caseRequest:trigger, previousGraph:graphHistory.current.length > 0,
    });
    setPanel("graph");
    requestAnimationFrame(() => {
      if (window.innerWidth <= 1180) panelScroll.current?.scrollIntoView({block:"start"});
    });
  }

  function selectFeature(hpoId) {
    changeTab("phenotypes"); setFeature(hpoId);
    requestAnimationFrame(() => document.getElementById("visit-feature-" + hpoId)?.scrollIntoView({block:"nearest"}));
  }

  function showAssistant() {
    setAssistant(current => ({open:true, placement:current?.placement || assistantPlacement()}));
    setPanel("");
  }

  function hideAssistant() {
    setAssistant(current => ({...current, open:false}));
    assistantTrigger.current?.focus({preventScroll:true});
  }

  function resizeTimeline(width) {
    setTimelineWidth(Math.max(184, Math.min(320, width)));
  }

  function startTimelineResize(event) {
    if (event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    timelineDrag.current = {id:event.pointerId, start:event.clientX, width:timelineWidth};
  }

  function dragTimeline(event) {
    const drag = timelineDrag.current;
    if (drag?.id === event.pointerId) resizeTimeline(drag.width + event.clientX - drag.start);
  }

  function openAssistantSource(source) {
    if (source.document_id) {
      onOpen({type:"document", id:source.document_id});
    } else if (source.workbench_url) {
      const url = new URL(source.workbench_url, window.location.origin);
      if (url.origin === window.location.origin && url.hash.startsWith("#knowledge?")) window.location.hash = url.hash;
    } else if (source.case_id !== id) {
      onOpen({type:"case", id:source.case_id, tab:source.tab, material:source.material_id});
    } else if (source.material_id) {
      openMaterial(source.material_id);
    } else {
      setPanel("");
      changeTab(source.tab);
    }
  }

  async function submit(version) {
    if (await act("submit", async () => setReceipt(await request(path + "/submit", {
      method:"POST", body:JSON.stringify({version})
    }, token)))) setSubmitting(false);
  }

  async function analyze(materialId) {
    runRequest.current?.abort();
    setCandidate("");
    const controller = new AbortController();
    runRequest.current = controller;
    await act("visual", async () => {
      const {run_id} = await request(path + "/materials/" + materialId + "/analyze", {method:"POST", signal:controller.signal}, token);
      const track = run => setVisualRun({materialId, run});
      const finished = await followAgentRun(run_id, token, controller.signal, track) ||
        await request("/v1/agent/runs/" + run_id, {signal:controller.signal}, token);
      track(finished);
    });
  }

  async function download(url, filename) {
    try {
      const blob = await fetchBlob(url, token);
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a"); link.href = objectUrl; link.download = filename; link.click();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch (err) { setError(err.message); }
  }

  function confirmPhenotype(hpoId, status, feature) {
    return act("phenotype", async () => {
      const state = await request("/v1/cases/" + id + "/phenotypes/" + encodeURIComponent(hpoId), {
        method:"PUT", body:JSON.stringify({
          status, ...(feature && {
            source_type:feature.source_type || "graph", source_text:feature.source_text,
            evidence_id:feature.evidence_id, ranking_job_id:feature.ranking_job_id,
          }),
        }),
      }, token).catch(async error => {
        if (error.status === 409) {
          const latest = await request(`/v1/cases/${id}/phenotypes`, {}, token).catch(() => null);
          if (latest) setRankState(latest);
        }
        throw error;
      });
      setRankState(state); setFeature(hpoId);
    }, "已写入本次就诊");
  }

  if (!data) return <div className="enc-initial">{error ? <><CircleAlert/>{error}<button onClick={() => refresh().then(() => setError("")).catch(err => setError(err.message))}>重试</button></> : <><LoaderCircle className="spin"/>打开就诊…</>}</div>;

  if (data.workspace_visible === false) return <div className="enc-initial" role="status">
    <span>当前工作台没有这条就诊记录。</span>
    <button onClick={() => onOpen({type:"clinical"})}>返回工作台</button>
  </div>;
  const {patient, materials, observations, rankings, documents} = data;
  const currentAdvice = phenotypeAdvice?.version === encounterVersion ? phenotypeAdvice : null;
  const knownFeatures = new Set(observations.map(item => item.hpo_id));
  const recommendations = currentAdvice?.suggestions.filter(item => !knownFeatures.has(item.hpo_id)) || [];
  const starters = currentAdvice?.starter_features?.filter(item => !knownFeatures.has(item.hpo_id)) || [];
  const followUps = completedRank && currentAdvice?.job === completedRank
    ? currentAdvice.questions.filter(item => item.ranking_job_id === completedRank) : [];

  const timeline = data.timeline.filter(item => !["visual_replay","report_draft","report_final"].includes(item.kind));
  const latestReceipt = receipt || data.receipts[0];
  const isCurrentReceipt = data.receipts.some(item => item.version === data.version);
  const current = materials.find(item => item.id === selectedMaterial) || materials[0];
  const materialPath = current ? path + "/materials/" + current.id : "";
  const entries = timeline.filter(item => item.material_id === current?.id);
  const extraction = entries.find(item => item.kind === "ocr");
  const analysis = entries.find(item => item.kind === "visual_run");
  const live = current && visualRun?.materialId === current.id ? visualRun.run : null;
  const savedAnalysis = entries.find(item => item.kind === "visual_run" && item.data.predictions?.length);
  const candidates = live?.result?.clinical?.package?.top_predictions || savedAnalysis?.data.predictions || [];
  const pages = current?.metadata.pages || extraction?.data.pages || 1;
  const activeCandidate = candidates.find(item => item.entity_id === chosenCandidate);
  const confirmedClue = observations.find(item => item.status === "present");
  const noteLinks = timeline.filter(item => item.kind === "ocr_confirmed" && patient.visit_note?.present_illness?.split("\n").includes(item.data.text));
  const changes = timeline.filter(item => item.kind === "phenotype");
  const graphFocus = panel === "graph";
  const docked = assistant?.placement === "dock";
  const assistantVisible = Boolean(assistant?.open && (!docked || !panel));

  function openEvent(item) {
    setTimelineSelection(item.id);
    if (item.kind === "ocr_confirmed") openLine(item.material_id, item.data);
    else if (item.kind === "phenotype") selectFeature(item.data.hpo_id);
    else if (item.kind === "receipt") setReceipt(data.receipts.find(r => r.receipt_id === item.data.receipt_id));
    else if (item.material_id) openMaterial(item.material_id);
    else changeTab("note");
  }

  return <ClinicalDesign><article className={`encounter encounter-room ${focus ? "is-focused" : ""}`} style={{"--enc-header-height":`${headerHeight}px`}}>
    <EncounterHeader headerRef={encounterHeader} assistantRef={assistantTrigger} patient={patient} visitNumber={data.visit_number}
      archived={isCurrentReceipt} assistantOpen={assistantVisible} assistantControls={assistant ? docked ? "encounter-assistant" : "case-assistant-window" : undefined}
      focus={focus} onBack={() => onOpen({type:"clinical"})} onAssistant={() => assistantVisible ? hideAssistant() : showAssistant()}
      onFocus={() => setFocus(value => !value)} onSubmit={() => setSubmitting(value => !value)}/>
    {submitting && <section className="enc-submit enc-card" aria-label="核对提交病历">
      <div><strong>{isCurrentReceipt ? "本版本已提交" : "确认提交本次就诊病历"}</strong>
      </div>
      <div className="enc-actions"><button onClick={() => setSubmitting(false)}>取消</button>
        <button className="enc-primary" disabled={Boolean(busy)} onClick={() => submit(data.version)}>{isCurrentReceipt ? "取回同一回执" : "确认提交病历"}</button></div>
    </section>}
    {latestReceipt && <div className="enc-receipt" role="status"><Check size={17}/><div><strong>病历已归档</strong><span>{latestReceipt.receipt_id} · {time(latestReceipt.received_at)}</span></div>
      {latestReceipt.version !== data.version && <small>先前版本</small>}
      <button disabled={Boolean(busy)} onClick={() => submit(latestReceipt.version)}>重取回执</button></div>}
    {error && <div className="enc-error enc-flash" role="alert"><CircleAlert size={16}/>{error}<button aria-label="关闭错误" onClick={() => setError("")}><X size={15}/></button></div>}
    {notice && <div className="enc-flash" role="status"><Check size={16}/>{notice}<button aria-label="关闭提示" onClick={() => setNotice("")}><X size={15}/></button></div>}
    <div className={`enc-layout ${panel ? "has-panel" : ""} ${graphFocus ? "has-graph" : ""}`}
      data-timeline-open={timelineOpen} data-dock-open={docked && assistantVisible} style={{"--timeline-width":`${timelineWidth}px`}}>
      <aside className="enc-timeline" aria-label="病程时间线">
        <button className="enc-timeline-toggle" aria-expanded={timelineOpen} aria-controls="enc-timeline-entries"
          aria-label={timelineOpen ? "收起病程时间线" : "展开病程时间线"}
          title={timelineOpen ? "收起病程时间线" : "展开病程时间线"} onClick={() => setTimelineOpen(current => !current)}>
          <History size={19}/><span>病程时间线</span>
          {timelineOpen ? <PanelLeftClose className="enc-timeline-toggle-icon" size={16}/>
            : <PanelLeftOpen className="enc-timeline-toggle-icon" size={16}/>}
        </button>
        <ol id="enc-timeline-entries" hidden={!timelineOpen}>
          {timeline.map(item => <li key={item.id}><button type="button" aria-current={timelineSelection === item.id ? "true" : undefined}
            onClick={() => openEvent(item)}>
            <small>{time(item.created_at)}</small><strong>{EVENTS[item.kind] || "就诊更新"}</strong>
            <span>{item.data.text || item.data.label || item.data.filename || item.data.summary || item.data.receipt_id || item.data.site}</span>
          </button></li>)}
          {!timeline.some(item => item.kind === "launch") && <li><button onClick={() => {setTimelineSelection(""); changeTab("note");}}>
            <strong>本次就诊病历</strong><span>{patient.chief_complaint}</span></button></li>}
        </ol>
        {timelineOpen && <div className="enc-timeline-resize" role="separator" aria-label="调整病程时间线宽度"
          aria-orientation="vertical" aria-valuemin={184} aria-valuemax={320} aria-valuenow={timelineWidth} tabIndex={0}
          onPointerDown={startTimelineResize} onPointerMove={dragTimeline} onLostPointerCapture={() => {timelineDrag.current = null;}}
          onKeyDown={event => {
            if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
            event.preventDefault();
            resizeTimeline(timelineWidth + (event.key === "ArrowLeft" ? -16 : 16));
          }}/>}
      </aside>
      <section className="enc-center" aria-label="就诊内容" ref={center}>
        <EncounterTabs active={tab} onChange={changeTab}>
        {tab === "note" && <div className="enc-content">
          {editing ? <OutpatientEditor token={token} patient={patient} version={editing} onConflict={message => {
              setEditing(false); setError(message); refresh().catch(() => {});
            }} onCancel={() => setEditing(false)} onSaved={() => act("note", () => setEditing(false), "病历已保存")}/> : <>
            <section className="enc-card"><div className="enc-section-head"><h2>门诊病历</h2><button onClick={() => setEditing(data.note_version)}>编辑病历</button></div>
              <dl className="enc-note"><dt>主诉</dt><dd>{patient.chief_complaint || "待填写"}</dd><dt>病灶部位</dt><dd>{patient.lesion_site || "待填写"}</dd></dl>
              <VisitSummary patient={patient}/>
              {noteLinks.length > 0 && <div className="enc-links"><strong>现病史 · 摘录来源</strong>{noteLinks.map(item => <button key={item.id} onClick={() => openLine(item.material_id, item.data)}><FileScan size={14}/>{item.data.text}<ChevronRight size={15}/></button>)}</div>}
            </section>
            <section className="enc-card"><h3>本次就诊关联</h3><div className="enc-actions">
              <button onClick={() => changeTab("materials")}><Image size={15}/>{materials.length} 份材料</button><button onClick={() => changeTab("phenotypes")}>{observations.length} 项表型</button>
            </div></section>
          </>}
        </div>}
        {tab === "materials" && <div className="enc-content">
          <div className="enc-section-head"><h2>材料与病灶</h2><button onClick={() => setUpload(!upload)}><Plus size={15}/>添加材料</button></div>
          {upload && <UploadForm path={path + "/materials"} token={token} materials={materials} onSaved={row => {
            openMaterial(row.id); refresh().catch(err => setError(err.message));
          }} onCancel={() => setUpload(false)}/>}
          <div className="enc-materials">{materials.map(item => <button key={item.id} aria-pressed={current?.id === item.id} onClick={() => openMaterial(item.id)}>
            {item.kind === "photo" ? <Image size={17}/> : <FileScan size={17}/>}<span><strong>{item.filename}</strong><small>{KINDS[item.kind]}{item.metadata.site ? " · " + item.metadata.site : ""}</small></span>
          </button>)}</div>
          {patient.has_image && <section className="enc-card"><h3>原病例病灶照片</h3><LocalImage className="enc-photo" url={`/v1/cases/${id}/image`} token={token} alt="原病例病灶"/></section>}
          {!current && !patient.has_image && !upload && <p className="enc-empty">暂无材料</p>}
          {current?.kind === "scan" && <section className="enc-card">
            <div className="enc-section-head"><div><h3>{current.filename}</h3><small>{current.metadata.pages || extraction?.data.pages || 1} 页</small></div><button onClick={() => openLine(current.id, {page:1})}><FileScan size={15}/>查看原页</button></div>
            {!extraction && <button className="enc-primary" disabled={Boolean(busy)} onClick={() => act("ocr", () => request(materialPath + "/extract", {method:"POST"}, token), "已保存文字摘录")}>
              <FileScan size={16}/>{busy === "ocr" ? "正在提取文字…" : entries.some(e => e.kind === "ocr_failed") ? "重试提取" : "提取病史文字"}</button>}
            {extraction && <><h4>扫描件摘录</h4><ul className="enc-ocr-lines">{extraction.data.lines.map(line => {
              const confirmed = entries.some(e => e.kind === "ocr_confirmed" && e.data.id === line.id);
              return <li key={line.id} className={selectedLine?.id === line.id && panel === "source" ? "selected" : ""}>
                <button aria-label={"定位原文：" + line.text} onClick={() => openLine(current.id, line)}><small>第 {line.page} 页</small>{line.text}</button>
                <button disabled={confirmed || Boolean(busy)} onClick={() => act("confirm", () => request(materialPath + "/ocr/" + line.id + "/confirm", {method:"POST"}, token), "摘录已写入现病史")}>{confirmed ? "已写入" : "确认入病历"}</button></li>;
            })}</ul>
            <Process><div className="enc-trace"><strong>{current.filename}</strong><span>已摘录 {extraction.data.lines.length} 行</span></div></Process></>}
            {!extraction && entries.some(e => e.kind === "ocr_failed") && <Process><div className="enc-trace">未能提取文字</div></Process>}
          </section>}
          {current?.kind === "photo" && <section className="enc-card">
            <div className="enc-section-head"><div><h3>{current.filename}</h3><small>{current.metadata.site || "未记录部位"} · {current.metadata.long_mm ?? "—"} × {current.metadata.short_mm ?? "—"} mm</small></div><button onClick={() => setMeasuring(!measuring)}>编辑测量</button></div>
            {measuring && <form className="enc-form" onSubmit={event => {
              event.preventDefault();
              const fields = new FormData(event.currentTarget);
              act("measurements", async () => {
                await request(materialPath + "/measurements", {method:"PUT", body:JSON.stringify({
                  site:fields.get("site"), long_mm:fields.get("long_mm") || null, short_mm:fields.get("short_mm") || null
                })}, token);
                setMeasuring(false);
              }, "已保存本处皮损的测量");
            }}><MeasurementsFields key={current.id} value={current.metadata}/><button className="enc-primary" disabled={Boolean(busy)}>保存测量</button></form>}
            <LocalImage url={materialPath + "/original"} token={token} className="enc-photo" alt={current.filename}/>
            <div className="enc-section-head"><h4>皮损候选</h4>
              <button disabled={Boolean(busy)} onClick={() => analyze(current.id)}>{busy === "visual" ? "正在分析…" : live?.status === "FAILED" || analysis?.data.status === "FAILED" ? "重试照片分析" : "分析照片"}</button></div>
            {candidates.length > 0 && <ul className="enc-candidates">{candidates.map(item => <li key={item.raw_label}><button disabled={!item.entity_id} aria-pressed={activeCandidate === item} onClick={() => { setCandidate(item.entity_id); showGraph(item.entity_id, {candidate:item}); }}>
              <span>{diseaseName(item)}</span><span>{(item.score * 100).toFixed(1)}%</span></button></li>)}</ul>}
            {candidates.length > 0 && (
              confirmedClue
                ? <button className="enc-primary" onClick={() => showGraph(activeCandidate?.entity_id || confirmedClue.hpo_id, {fromHistory:true, candidate:activeCandidate})}><GitBranch size={17}/>结合病史查依据</button>
                : <button onClick={() => changeTab("phenotypes")}><GitBranch size={17}/>核对病例表型</button>
            )}
            {live && <Process title={live.status === "FAILED" ? "查看生成过程 · 分析失败" : "查看生成过程 · 本次分析"}><DshTimeline run={live}/></Process>}
            {!live && analysis && <Process title="查看生成过程 · 最近分析"><RunDetails id={analysis.data.run_id} token={token}/></Process>}
          </section>}
          {current?.kind === "markdown" && <section className="enc-card"><h3>{current.filename}</h3><OriginalText key={current.id} url={materialPath + "/original"} token={token}/><button onClick={() => download(materialPath + "/original", current.filename)}>下载 Markdown 原文</button></section>}
          {documents.length > 0 && <section className="enc-card"><h3>本次就诊文档</h3>{documents.map(doc => <div className="enc-section-head" key={doc.id}><div><strong>{doc.title}</strong><small>{doc.filename} · 修订 {doc.revision}</small></div><div className="enc-actions"><button onClick={() => onOpen({type:"document",id:doc.id})}>打开文档</button><button onClick={() => download(`/v1/agent/documents/${doc.id}/download`, doc.filename)}>下载原文</button></div></div>)}</section>}
        </div>}
        {tab === "phenotypes" && <div className="enc-content">
          <section className="enc-card"><div className="enc-section-head"><div><h2>表型核对</h2></div></div>
            {(recommendations.length > 0 || starters.length > 0) &&
              <section className="enc-phenotype-suggestions" aria-label={recommendations.length ? "病历推荐表型" : "常见皮肤表型"}>
                <h3>{recommendations.length ? "病历推荐表型" : "常见皮肤表型"}</h3>
                {(recommendations.length ? recommendations : starters).map(item => <div className="enc-followup" key={item.hpo_id}>
                  <div>
                    <p>{item.label}</p>
                    {item.source_text && <blockquote><span>{item.source_field || "病历原句"}</span>{item.source_text}</blockquote>}
                  </div>
                  <div className="enc-actions" role="group" aria-label={item.label}>
                    <button className="enc-primary" disabled={Boolean(busy)} onClick={() => confirmPhenotype(item.hpo_id, "present", item)}>已确认有</button>
                    <button disabled={Boolean(busy)} onClick={() => confirmPhenotype(item.hpo_id, "absent", item)}>明确无</button>
                  </div>
                </div>)}
              </section>}
            {!currentAdvice && <div className="enc-phenotype-loading" role="status">正在读取病历线索…</div>}
            <Process title="手动补充表型">
              <PhenotypePicker token={token} disabled={Boolean(busy)} onConfirm={confirmPhenotype}/>
            </Process>
            {observations.map(obs => <div id={"visit-feature-" + obs.hpo_id} key={obs.hpo_id} className={`enc-phenotype ${selectedFeature === obs.hpo_id ? "selected" : ""}`}>
              <div><button className="enc-link" onClick={() => showGraph(obs.hpo_id, {sourceFeature:obs.hpo_id})}>{obs.label} <GitBranch size={13}/></button><small>{obs.source_text || "医生录入"}</small></div>
              <select aria-label={obs.label + "核对状态"} value={obs.status} disabled={Boolean(busy)} onChange={e => confirmPhenotype(obs.hpo_id, e.target.value, obs)}>{Object.entries(STATUS).map(([id,label]) => <option key={id} value={id}>{label}</option>)}</select>
            </div>)}
          </section>
          <section className="enc-card"><div className="enc-section-head"><div><h3>表型排序</h3><small>{rankState?.job?.status === "FAILED" ? "排序未完成" : ["QUEUED","RUNNING"].includes(rankState?.job?.status) ? "正在排序…" : rankState?.rank_prompt && !observations.some(item => item.status !== "pending") ? "待核对表型" : rankState?.rank_prompt ? "排序暂不可用" : null}</small></div>
          {rankState?.rank_ready && !["QUEUED","RUNNING"].includes(rankState?.job?.status) && <button disabled={Boolean(busy)} onClick={() => act("ranking", async () => {
            const job = await request(`/v1/cases/${id}/phenotype-rankings?retry=${rankState.job?.status === "FAILED"}`, {method:"POST"}, token);
            setRankState(current => ({...current,job}));
          })}>{rankState.job?.status === "FAILED" ? "重试排序" : "按已确认表型排序"}</button>}</div></section>
          {followUps.length > 0 &&
            <section className="enc-card enc-followups" aria-labelledby="enc-followup-heading">
              <h3 id="enc-followup-heading">下一步追问</h3>
              {followUps.map(item => <div className="enc-followup" key={item.hpo_id}>
                <p>{item.question}</p>
                <div className="enc-actions" role="group" aria-label={item.label}>
                  <button className="enc-primary" disabled={Boolean(busy)} onClick={() => confirmPhenotype(item.hpo_id, "present", item)}>已确认有</button>
                  <button disabled={Boolean(busy)} onClick={() => confirmPhenotype(item.hpo_id, "absent", item)}>明确无</button>
                </div>
                {item.basis && <details><summary>区分依据</summary>
                  <ul>{Object.entries(item.basis).map(([name, frequency]) => <li key={name}>{name} · {frequency}</li>)}</ul>
                </details>}
              </div>)}
            </section>}
          <RankingChanges rankings={rankings} showGraph={showGraph} onInput={selectFeature}
            loading={["QUEUED","RUNNING"].includes(rankState?.job?.status)}/>
          {changes.length > 0 && <section className="enc-card"><h3>实际输入变化</h3><ul className="enc-changes">{changes.map(item => <li key={item.id}>
            <button className="enc-link" onClick={() => selectFeature(item.data.hpo_id)}>{item.data.label}</button><span>{STATUS[item.data.before] || "未记录"}</span><ArrowRight size={14}/><strong>{STATUS[item.data.after]}</strong><small>{time(item.created_at)}</small>
          </li>)}</ul></section>}
        </div>}
        </EncounterTabs>
      </section>
      <div className="encounter-companion" hidden={Boolean(panel)}>
        {!assistantVisible && <EncounterOverview materialCount={materials.length}
          confirmedCount={observations.filter(item => item.status !== "pending").length} active={tab} onChange={changeTab}/>}
        {docked && <Suspense fallback={<span role="status">正在打开病例助手…</span>}>
          <EncounterAssistant hidden={!assistantVisible} onClose={hideAssistant}
            onPopOut={() => setAssistant(current => ({...current, placement:"float"}))}
            id={id} token={token} onSource={openAssistantSource} onSaved={refresh}
        onDocument={doc => onOpen({type:"document", id:doc.document_id, data:doc})}/>
        </Suspense>}
      </div>
      <aside className="enc-evidence" aria-label="证据面板" ref={panelScroll} inert={!panel}>
        <div className="enc-panel-head"><h2>{graphFocus ? "知识图谱与依据" : "扫描件原页"}</h2>
          <button aria-label="收起证据" onClick={() => setPanel("")}><X size={17}/></button></div>
        {panel === "source" && selectedLine && current && <div className="enc-source">
          <div className="enc-section-head"><p>第 {selectedLine.page} / {pages} 页 · {current.filename}</p>
            {pages > 1 && <div className="enc-source-pages">
              <button disabled={selectedLine.page === 1} onClick={() => setLine({page:selectedLine.page - 1})}>上一页</button>
              <button disabled={selectedLine.page === pages} onClick={() => setLine({page:selectedLine.page + 1})}>下一页</button>
            </div>}</div><LocalImage url={materialPath + "/pages/" + selectedLine.page} token={token} bbox={selectedLine.bbox} alt={"扫描件原页第 " + selectedLine.page + " 页"}/>
          {selectedLine.text && <blockquote>{selectedLine.text}</blockquote>}
          <button className="enc-link" onClick={() => download(materialPath + "/original", current.filename)}>下载扫描原件</button>
        </div>}
        {graph && <div className="enc-graph" hidden={!graphFocus}><div className="enc-graph-key">
          {current?.kind === "photo" && <button onClick={() => openMaterial(current.id)}>返回关联照片</button>}
          {graph.nodeId?.startsWith("HP:") && <button onClick={() => selectFeature(graph.nodeId)}>定位病例表型</button>}
          </div><Suspense fallback={<p role="status">正在打开局部图谱…</p>}><KnowledgeGraph token={token} context={graph}
            change={(patch, replace) => {
              if (!replace && graph) graphHistory.current.push(graph);
              setGraph(current => ({...current,...patch,caseId:id,previousGraph:graphHistory.current.length > 0}));
            }}
            goBack={() => {
              const previous = graphHistory.current.pop();
              if (previous) setGraph({...previous,caseRequest:0,previousGraph:graphHistory.current.length > 0});
            }}
            onCaseWrite={() => refresh().catch(() => {})} /></Suspense></div>}
      </aside>
    </div>
    {assistant && !docked && <Suspense fallback={null}>
      <CaseAssistant open={assistant.open} onClose={hideAssistant} id={id} token={token} patient={patient} visitNumber={data.visit_number}
        onChooseCase={caseId => onOpen({type:"case",id:caseId,assistant:true})}
        onNewCase={() => onOpen({type:"newCase",assistant:true})}
        onSource={openAssistantSource} onSaved={refresh}
        onDocument={doc => onOpen({type:"document", id:doc.document_id, data:doc})}/>
    </Suspense>}
  </article></ClinicalDesign>;
}
