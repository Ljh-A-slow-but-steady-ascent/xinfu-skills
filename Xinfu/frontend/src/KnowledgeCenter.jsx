import KnowledgeLibrary from "./KnowledgeLibrary";
import PublishedCitation from "./PublishedCitation";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Activity, BarChart3, BookOpen, BrainCircuit, Check, CircleAlert, Database, FileText, GitBranch, Gauge, Layers3, LoaderCircle, RefreshCw, Upload, X } from "lucide-react";
import { request } from "./api";
import Publications from "./Publications";
import TrainingReplay, { useReplayThumbnails } from "./TrainingReplay";
import { summarizeValidation } from "./trainingReplay";
import "./knowledge.css";
import "./knowledge-layout.css";

const KnowledgeGraph = lazy(() => import("./KnowledgeGraph"));

function StatCard({ label, value, icon, tone = "teal" }) {
  return <div className={`kb-stat-card stat-${tone}`}><div className="kb-stat-icon">{icon}</div><span>{label}</span><strong>{value}</strong></div>;
}

function Overview({ data, onRefresh, loading, error }) {
  const index = data?.active_index;
  const kindNames = {literature_full_text: "文献全文", health_topic_summary: "MedlinePlus 皮肤病资料", guideline_summary: "指南摘要", source_summary: "来源条目", local_rule: "本地规则", literature_metadata: "文献题录", literature_abstract: "文献摘要", public_document: "公开文档"};
  const distribution = (index?.distribution || []).map(({kind, chunks}) => ({label: kindNames[kind] || kind, chunks}));
  const total = index?.chunks ?? 0;
  const max = Math.max(1, ...distribution.map((item) => item.chunks));
  const compact = (value) => value.toLocaleString("zh-CN");
  return <div className="kb-overview">
    <header className="kb-hero knowledge-hero"><h2>资料总览</h2><button className="kb-refresh" onClick={onRefresh} disabled={loading}><RefreshCw className={loading ? "spin" : ""} size={14} />{loading ? "刷新中" : "刷新"}</button></header>
    {error && <div className="knowledge-state state-error" role="status"><CircleAlert size={17} /><span>{error}</span><button onClick={onRefresh}>重新加载</button></div>}
    <div className="kb-stat-grid">
      <StatCard label="知识片段" value={index ? compact(total) : "—"} icon={<Layers3 />} />
      <StatCard label="文档" value={index?.documents ?? "—"} icon={<BookOpen />} />
      <StatCard label="资料类型" value={index ? distribution.length : "—"} icon={<GitBranch />} />
      <StatCard label="待审核" value={data?.pending_upload_count ?? "—"} icon={<Upload />} tone="blue" />
    </div>
    <div className="knowledge-overview-grid knowledge-domain-grid">
      <section className="kb-panel knowledge-domain-table"><div className="kb-panel-title"><div><span>收录明细</span></div><BookOpen size={18} /></div>
        <table aria-label="各类资料片段数"><thead><tr><th>资料类型</th><th>片段数</th></tr></thead><tbody>{distribution.map((item) => <tr key={item.label}><td>{item.label}</td><td>{compact(item.chunks)}</td></tr>)}</tbody><tfoot><tr><td>总计</td><td>{total ? compact(total) : "—"}</td></tr></tfoot></table>
      </section>
      <section className="kb-panel knowledge-domain-distribution"><div className="kb-panel-title"><div><span>来源构成</span></div><Layers3 size={18} /></div>
        <div className="domain-distribution">{distribution.map((item, index) => <div className="domain-distribution-row" key={item.label}><div><span>{item.label}</span><strong>{compact(item.chunks)}</strong></div><div className="domain-bar-track"><i style={{ width: `${item.chunks / max * 100}%`, animationDelay: `${index * 30}ms` }} /></div></div>)}</div>
      </section>
    </div>
  </div>;
}

function ConfusionMatrix({ matrix, classes, names }) {
  const max = Math.max(1, ...matrix.flat());
  return <div className="pad-matrix-wrap">
    <table className="pad-matrix" aria-label="混淆矩阵，实际类别在行，预测类别在列">
      <thead><tr><th scope="col">实际 / 预测</th>{classes.map(code => <th key={code} scope="col" title={names[code]}>{code}</th>)}</tr></thead>
      <tbody>{matrix.map((row, r) => <tr key={classes[r]}>
        <th scope="row" title={names[classes[r]]}>{classes[r]}</th>
        {row.map((count, c) => <td key={classes[c]} style={{"--intensity":count / max}}
          data-diagonal={r === c} title={`${names[classes[r]]} → ${names[classes[c]]}：${count} 张`}>{count}</td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}

const EMPTY_FRAMES = [];
const formatPercent = (value) => Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : "—";

function TrainingObservatory({ token }) {
  const [recording, setRecording] = useState(null);
  const [position, setPosition] = useState(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const thumbnails = useReplayThumbnails(recording?.samples, token);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    request("/v1/observatory/pad/replay", {signal:controller.signal}, token)
      .then((result) => { if (!controller.signal.aborted) setRecording(result); })
      .catch(() => { if (!controller.signal.aborted) setError("无法读取训练记录"); });
    return () => controller.abort();
  }, [token, retry]);

  const frames = recording?.frames ?? EMPTY_FRAMES;
  const cursor = Math.min(position ?? frames.length - 1, frames.length - 1);
  const point = frames[cursor];
  const metrics = summarizeValidation(point?.validation_matrix);
  const names = recording?.class_names_cn || {};

  return <div className="kb-training pad-observatory">
    <header className="observatory-heading"><h2>训练观察</h2></header>
    {error && <div className="knowledge-state state-error" role="alert"><CircleAlert size={17}/>{error}
      <button onClick={() => setRetry((value) => value + 1)}>重试</button>
    </div>}
    <div className="training-metrics" aria-label="当前轮次指标" data-epoch={point?.epoch}>
      <StatCard label="准确率" value={formatPercent(metrics?.accuracy)} icon={<Activity/>}/>
      <StatCard label="均衡准确率" value={formatPercent(metrics?.balancedAccuracy)} icon={<Gauge/>} tone="blue"/>
      <StatCard label="Macro-F1" value={formatPercent(metrics?.macroF1)} icon={<BarChart3/>} tone="violet"/>
    </div>
    <TrainingReplay points={frames} cursor={cursor} onPosition={setPosition} samples={recording?.samples}
      images={thumbnails} labelNames={names} status={error ? "训练回放暂不可用" : "正在读取训练记录…"}/>
    {point && !metrics && <div className="knowledge-state" role="status">当前轮次暂无完整的验证指标</div>}
    {metrics && recording?.class_names?.length > 0 && <div className="training-layout layout-half">
      <section className="kb-panel"><header className="kb-panel-title"><h3>混淆矩阵</h3><BrainCircuit size={18}/></header>
        <ConfusionMatrix matrix={point.validation_matrix} classes={recording.class_names} names={names}/>
      </section>
      <section className="kb-panel"><header className="kb-panel-title"><h3>逐类别 F1</h3><BarChart3 size={18}/></header>
        <div className="pad-f1-list">{recording.class_names.map((code, index) => <div className="pad-f1-row" key={code}>
          <span>{names[code] || code}</span>
          <meter min="0" max="1" value={metrics.f1[index]} aria-label={`${names[code] || code} F1`}/>
          <strong>{formatPercent(metrics.f1[index])}</strong>
        </div>)}</div>
      </section>
    </div>}
  </div>;
}

export default function KnowledgeCenter({ token, section, graphContext, onGraph, onTab }) {
  const [tab, setTab] = useState("overview"); const [overview, setOverview] = useState(null); const uploadRef = useRef(null); const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true); const [error, setError] = useState(""); const [uploading, setUploading] = useState(false);
  async function load() { setLoading(true); setError(""); try { setOverview(await request("/v1/knowledge/overview", {}, token)); } catch { setError("资料暂时无法加载。"); } finally { setLoading(false); } }
  useEffect(() => { load(); }, [token]);
  async function upload(file) { if (!file) return; setUploading(true); const form = new FormData(); form.append("file", file); try { const result = await request("/v1/knowledge/uploads", { method: "POST", body: form }, token); setNotice(`已接收 ${result.filename}，待审核`); await load(); } finally { setUploading(false); } }
  const currentTab = graphContext ? "graph" : section === "skin-corpus" ? "items" : section || tab;
  function selectTab(value) {
    setTab(value);
    if (value === "graph" && (!graphContext || graphContext.chunkId)) onGraph({chunkId:"", indexVersion:""});
    else if (value !== "graph" && (graphContext || section || value === "publications")) onTab(value);
  }
  return <div className="kb-center"><div className={`kb-tabs ${currentTab === "graph" ? "kg-tab-active" : ""}`} role="tablist" aria-label="资料与训练"><button role="tab" aria-selected={currentTab === "overview"} className={currentTab === "overview" ? "active" : ""} onClick={() => selectTab("overview")}><Database size={15} />资料总览</button>{section === "publications" && <button role="tab" aria-selected={currentTab === "publications"} className={currentTab === "publications" ? "active" : ""} onClick={() => selectTab("publications")}><FileText size={15} />文献解析</button>}<button role="tab" aria-selected={currentTab === "items"} className={currentTab === "items" ? "active" : ""} onClick={() => selectTab("items")}><BookOpen size={15} />资料库</button><button role="tab" aria-selected={currentTab === "graph"} className={currentTab === "graph" ? "active" : ""} onClick={() => selectTab("graph")}><GitBranch size={15} />知识图谱</button>{<button role="tab" aria-selected={currentTab === "training"} className={currentTab === "training" ? "active" : ""} onClick={() => selectTab("training")}><Activity size={15} />训练观察</button>}<input ref={uploadRef} type="file" accept=".md,.txt,.json,.csv,image/jpeg,image/png,image/webp" hidden onChange={(event) => { upload(event.target.files?.[0]).catch(() => setNotice("上传失败，请稍后重试")); event.target.value = ""; }} />{section === "publications" && <button className="kb-upload-button" disabled={uploading} onClick={() => uploadRef.current?.click()}>{uploading ? <LoaderCircle className="spin" size={14} /> : <Upload size={14} />}{uploading ? "正在上传" : "上传资料"}</button>}</div>{notice && <div className="kb-notice" role="status"><Check size={15} />{notice}<button aria-label="关闭提示" onClick={() => setNotice("")}><X size={13} /></button></div>}<div className="knowledge-tab-panel" key={currentTab} role="tabpanel">{currentTab === "graph" && (graphContext?.chunkId ? <PublishedCitation
    token={token} chunkId={graphContext.chunkId} indexVersion={graphContext.indexVersion}
    onSelectChunk={id => onGraph({chunkId:id})} />
    : <Suspense fallback={<div className="knowledge-state" role="status"><LoaderCircle className="spin" size={18}/>正在打开知识图谱…</div>}>
      <KnowledgeGraph token={token} context={graphContext} change={onGraph} />
    </Suspense>)}{currentTab === "publications" && <Publications token={token}/>}{currentTab === "overview" && <Overview data={overview} onRefresh={load} loading={loading} error={error} />}{currentTab === "items" && <KnowledgeLibrary key={section === "skin-corpus" ? "medlineplus" : "all"}
      token={token} initialCategory={section === "skin-corpus" ? "medlineplus" : ""} />}
      {currentTab === "training" && <TrainingObservatory token={token} />}</div></div>;
}
