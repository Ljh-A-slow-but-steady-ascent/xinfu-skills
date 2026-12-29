import ExtensionCatalog from "./ExtensionCatalog";
import OutpatientEditor from "./OutpatientEditor";
import React, { useEffect, useMemo, useState } from "react";
import { Check, ChevronLeft, Download, Eye, BookOpen, LoaderCircle, LogOut, Menu, Pencil, ShieldCheck, Stethoscope, Trash2, X } from "lucide-react";
import { authApi, fetchBlob, request } from "./api";
import { BrandMark } from "./Brand";
import DocumentLibrary from "./DocumentLibrary";
import { browserStorage, isTrialSession, TOKEN_KEY } from "./storage";

const KnowledgeCenter = React.lazy(() => import("./KnowledgeCenter"));

const ClinicalHome = React.lazy(() => import("./ClinicalHome"));
const EncounterView = React.lazy(() => import("./EncounterView"));
const CaseAssistantPicker = React.lazy(() => import("./CaseAssistant").then(module => ({default:module.CaseAssistantPicker})));
const LazyMarkdown = React.lazy(() => import("./RichMarkdown"));
function Markdown(props) {
  return <React.Suspense fallback={<span className="content-loading">正在打开内容…</span>}><LazyMarkdown {...props} /></React.Suspense>;
}

const GRAPH_PARAMS = { entityId: "entity", caseId: "case", packageId: "package", jobId: "job",
  group:"group",candidateId:"candidate",kind:"kind",relation:"relation",depth:"depth",offset:"offset",version: "version", evidenceId: "evidence", suggestedId: "suggested", excerptRef: "ref", edgeId: "edge", nodeId: "node", query: "q", chunkId: "chunk", indexVersion: "index" };

function viewFromLocation() {
  const hash = window.location.hash;
  if (hash === "#workbench") return {type:"clinical"};
  const section = hash.slice(1);
  if (["overview", "items", "skin-corpus", "training", "publications"].includes(section)) return {type:"knowledge", section};
  if (hash === "#management") return {type:"admin"};
  if (hash.startsWith("#encounter?")) {
    const params = new URLSearchParams(hash.split("?")[1]);
    if (params.has("case")) return {type:"case",id:params.get("case"),tab:params.get("tab"),
      material:params.get("material"), assistant:params.get("assistant") === "1"};
  }
  if (hash === "#case-assistant") return {type:"assistant"};
  if (hash === "#case-assistant/select") return {type:"assistantPicker"};
  if (hash === "#outpatient/new" || hash === "#outpatient/new?from=assistant") return {type:"newCase", assistant:hash.includes("?")};
  if (hash === "#reports") return {type:"clinical"};
  if (hash === "#documents") return {type:"documents"};
  if (hash.startsWith("#document?")) {
    const id = new URLSearchParams(hash.slice(10)).get("id");
    if (id) return {type:"document", id};
  }
  if (hash === "#cases") return {type:"clinical"};
  const stored = window.history.state?.xinfuWorkspace && window.history.state.view;
  if (stored && !hash) {
    if (["rare","cases","reports"].includes(stored?.type)) return {type:"clinical"};
    return stored || {type:"clinical"};
  }
  if (stored?.graph && graphUrl(stored.graph) === hash) return stored;
  if (!window.location.hash.startsWith("#knowledge")) return null;
  const params = new URLSearchParams(window.location.hash.split("?")[1] || "");
  return { type: "knowledge", graph: Object.fromEntries(Object.entries(GRAPH_PARAMS)
    .filter(([, name]) => params.has(name)).map(([key, name]) => [key, key==="depth"?(params.get(name)==="2"?2:1):key==="offset"?Math.max(0,parseInt(params.get(name),10)||0):params.get(name)])) };
}

function graphUrl(graph) {
  const params = new URLSearchParams();
  for (const [key, name] of Object.entries(GRAPH_PARAMS)) if (graph[key]) params.set(name, graph[key]);
  return `#knowledge${params.size ? "?" + params : ""}`;
}

function historyView(view) {
  if (view?.type === "document") return {type:"document", id:view.id};
  return view;
}

function friendlyError(error, fallback = "暂时无法完成，请稍后重试。") {
  if (error?.status === 401) return "登录已过期，请重新登录。";
  if (error?.status >= 500) return "服务暂时没有响应，请稍后重试。";
  const message = String(error?.message || "");
  if (!message || message.length > 180 || /Method Not Allowed|Not Found|Forbidden|Bad Request|Internal Server Error|Failed to fetch|NetworkError|Traceback|Exception|Error:|API_KEY|DERMAGUARD|SQLAlchemy|\/home\/|\/media\/|\/tmp\/|ModuleNotFound|RuntimeError|checkpoint|密钥|提供方|模型不可用|模型响应|未配置.*模型/i.test(message)) return fallback;
  return message;
}

const rareKey = (userId) => `xinfu_rare_packages_${userId}`;

function loadRarePackages(userId) {
  try {
    const parsed = JSON.parse(browserStorage.getItem(rareKey(userId)) || "[]");
    if (Array.isArray(parsed)) return parsed;
  } catch { /* use a clean store */ }
  return [];
}

function WorkspaceNavigation({ open, activeView, user, onToggle, onWorkspace, onLogout }) {
  const navigation = [
    ["clinical", Stethoscope, "临床工作台"], ["knowledge", BookOpen, "医学知识库"],
    ["admin", ShieldCheck, "管理与扩展"],
  ];
  const displayName = user.full_name || user.username || "医";
  const exitLabel = isTrialSession() ? "退出体验" : "退出登录";
  return <header className="workspace-shell-header">
    <div className="shell-nav-layout">
    <button type="button" className="shell-brand" aria-label="信肤工作台首页" onClick={() => onWorkspace("clinical")}><BrandMark size={34} tone="light" /><strong>信肤</strong></button>
    <button type="button" className="shell-nav-menu" aria-controls="workspace-navigation" aria-expanded={open}
      aria-label={open ? "关闭工作台导航" : "打开工作台导航"} onClick={onToggle}>
      {open ? <X size={20} aria-hidden="true"/> : <Menu size={20} aria-hidden="true"/>}
    </button>
    <nav className="shell-navigation" aria-label="工作空间" id="workspace-navigation" data-open={open}>{navigation.map(([type, Icon, label]) => {
      const selected = activeView === type || type === "clinical" && ["case", "newCase", "assistant", "assistantPicker", "documents", "document"].includes(activeView);
      return <button type="button" key={type} className={selected ? "selected" : ""}
        aria-current={selected ? "page" : undefined} aria-label={label} title={label}
        onClick={() => onWorkspace(type)}><Icon size={17} aria-hidden="true" /><span>{label}</span></button>;
    })}</nav>
    <div className="shell-account"><span className="shell-account-avatar" aria-hidden="true">{displayName[0]}</span>
      <span className="shell-account-name">{displayName}</span>
      <button type="button" title={exitLabel} aria-label={exitLabel} onClick={onLogout}><LogOut size={17} aria-hidden="true"/></button>
    </div>
    </div>
  </header>;
}

function evidenceImageMarkdown(content, title, rarePackages) {
  const text = String(content || "");
  if (/!\[/.test(text)) return text;
  const pkgId = (String(title || "") + "\n" + text.slice(0, 800)).match(/RARE-\d{8}-\d{6}-[A-F0-9]{6}/i)?.[0];
  if (!pkgId) return text;
  const pkg = (rarePackages || []).find((item) => item.package_id === pkgId);
  if (!pkg?.image_preview) return text;
  return `## 患者病灶图像\n\n![患者病灶图片](evidence-image://${pkgId})\n\n${text}`;
}

function DocumentEditor({ item, token, rarePackages, onOpenCase, onDeleted }) {
  const [documentData, setDocumentData] = useState(null);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [status, setStatus] = useState("");
  const [viewMode, setViewMode] = useState("preview");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const path = "/v1/agent/documents/" + encodeURIComponent(item.document_id);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setStatus("");
    request(path, {signal:controller.signal}, token).then(doc => {
      if (controller.signal.aborted) return;
      setDocumentData(doc);
      setContent(doc.content);
      setTitle(doc.title);
    }).catch(error => {
      if (!controller.signal.aborted) setStatus(friendlyError(error));
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [path, token]);

  async function save() {
    setSaving(true);
    setStatus("");
    try {
      const saved = await request(path, {method:"PUT", body:JSON.stringify({title, content})}, token);
      setDocumentData(saved);
      setStatus(`已保存第 ${saved.revision} 版`);
    } catch (error) {
      setStatus(friendlyError(error));
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (!window.confirm(`确定删除文档“${documentData.filename}”？`)) return;
    try {
      await request(path, {method:"DELETE"}, token);
      onDeleted();
    } catch (error) {
      setStatus(friendlyError(error));
    }
  }

  async function download() {
    try {
      const url = URL.createObjectURL(await fetchBlob(path + "/download", token));
      const link = document.createElement("a");
      link.href = url;
      link.download = documentData.filename;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setStatus(friendlyError(error));
    }
  }

  if (loading) return <div className="drawer-state"><LoaderCircle className="spin" />正在读取文档…</div>;
  if (!documentData) return <div className="drawer-state">{status}</div>;
  const preview = evidenceImageMarkdown(content, title, rarePackages);
  return <div className="editor-view">
    <div className="editor-meta">
      <div>
        <input className="editor-title" aria-label="文档名称" value={title} onChange={event => setTitle(event.target.value)} />
        <span>{documentData.filename} · 第 {documentData.revision} 版</span>
      </div>
      <div className="editor-actions">
        {documentData.case_id && <button onClick={() => onOpenCase(documentData.case_id)}>返回本次就诊</button>}
        <span className="editor-tabs">
          <button className={viewMode === "edit" ? "active" : ""} onClick={() => setViewMode("edit")}><Pencil size={14} />编辑</button>
          <button className={viewMode === "preview" ? "active" : ""} onClick={() => setViewMode("preview")}><Eye size={14} />预览</button>
        </span>
        <button onClick={download}><Download size={14} />下载文件</button>
        <button className="danger-button" onClick={remove}><Trash2 size={14} />删除</button>
        <button className="primary" disabled={saving} onClick={save}><Check size={15} />保存新版本</button>
      </div>
    </div>
    {viewMode === "edit" ? <textarea aria-label="文档正文" value={content} onChange={event => setContent(event.target.value)} /> :
      <div className="markdown-preview"><Markdown token={token} rarePackages={rarePackages}>{preview}</Markdown></div>}
    <div className="save-state" role="status">{status}</div>
  </div>;
}

class WorkspaceErrorBoundary extends React.Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error) { console.error("Workspace render error", error); }
  render() { if (!this.state.error) return this.props.children; return <div className="drawer-state error"><strong>页面暂时无法显示</strong><button onClick={() => this.setState({ error: null })}>重试</button></div>; }
}

function WorkspaceDrawer({ view, token, rarePackages, onClose, onOpen, onGraph, onTab }) {
  const titles = {
    clinical:"临床工作台", assistantPicker:"选择病例", admin:"管理与扩展",
    newCase:"新建门诊病历", documents:"历史工作文档", knowledge:"医学知识库",
    case:"就诊详情", document:"工作文档",
  };
  const workbench = view.type === "clinical" || view.type === "assistant";
  const clinical = workbench || ["case", "admin", "assistantPicker"].includes(view.type);
  return <div className={`workspace-drawer ${clinical ? "enc-workspace" : ""} ${workbench ? "clinical-workbench" : ""} ${view.type === "case" ? "case-workspace" : ""}`}>
    {!workbench && view.type !== "case" && <header>
      <button type="button" title="返回" aria-label="返回" onClick={onClose}><ChevronLeft size={18} aria-hidden="true"/></button>
      <strong>{titles[view.type]}</strong>
    </header>}
    <main className={view.type === "knowledge" ? "workspace-knowledge" : clinical ? "workspace-encounter" : undefined}
      key={`${view.type}-${view.id || ""}-${view.mode || ""}`}>
      {view.type === "newCase" && <OutpatientEditor token={token}
        onCancel={() => onOpen({type:view.assistant ? "assistantPicker" : "clinical"})}
        onSaved={record => onOpen({type:"case", id:record.case_id, assistant:view.assistant})}/>}
      {workbench && <React.Suspense fallback={<div className="drawer-state"><LoaderCircle className="spin"/>正在打开工作台…</div>}>
        <ClinicalHome token={token} initialAssistant={view.type === "assistant"} onOpen={onOpen}/>
      </React.Suspense>}
      {view.type === "assistantPicker" && <React.Suspense fallback={<p role="status">正在打开病例选择…</p>}>
        <CaseAssistantPicker token={token} onOpen={onOpen}/>
      </React.Suspense>}
      {view.type === "admin" && <ExtensionCatalog token={token} onOpen={onOpen}/>}
      {view.type === "case" && <React.Suspense fallback={<div className="drawer-state"><LoaderCircle className="spin"/>正在打开就诊…</div>}>
        <EncounterView key={JSON.stringify([view.tab,view.material,view.assistant])}
        token={token} id={view.id} initialTab={view.tab}
        initialMaterial={view.material} initialAssistant={view.assistant} onOpen={onOpen} />
      </React.Suspense>}
      {view.type === "documents" && <DocumentLibrary token={token} onOpen={onOpen}/>}
      {view.type === "knowledge" && <React.Suspense fallback={<div className="drawer-state"><LoaderCircle className="spin"/>正在打开资料…</div>}>
        <KnowledgeCenter token={token} section={view.section} graphContext={view.graph}
          onGraph={onGraph} onTab={onTab}/>
      </React.Suspense>}
      {view.type === "document" && <WorkspaceErrorBoundary><DocumentEditor item={view.data || {document_id:view.id}}
        token={token} rarePackages={rarePackages} onDeleted={onClose}
        onOpenCase={id => onOpen({type:"case", id, tab:"materials"})}/></WorkspaceErrorBoundary>}
    </main>
  </div>;
}

function ReturnToWebsite() {
  useEffect(() => {
    if (isTrialSession()) window.location.replace(window.location.pathname + "#top");
    else window.location.reload();
  }, []);
  return null;
}

export default function App() {
  const [token, setToken] = useState(() => browserStorage.getItem(TOKEN_KEY) || "");
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(Boolean(token));
  const [profileUnavailable, setProfileUnavailable] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [view, setWorkspaceView] = useState(() => viewFromLocation() || {type:"clinical"});
  const rarePackages = useMemo(() => user ? loadRarePackages(user.id) : [], [user]);

  useEffect(() => {
    const restore = () => {
      setWorkspaceView(viewFromLocation() || {type:"clinical"});
      setMenuOpen(false);
    };
    const dismissMenu = event => { if (event.key === "Escape") setMenuOpen(false); };
    const expired = () => { browserStorage.clearClinicalSession(); setToken(""); setUser(null); };
    window.addEventListener("keydown", dismissMenu);
    window.addEventListener("popstate", restore);
    window.addEventListener("hashchange", restore);
    window.addEventListener("xinfu:unauthorized", expired);
    return () => {
      window.removeEventListener("keydown", dismissMenu);
      window.removeEventListener("popstate", restore);
      window.removeEventListener("hashchange", restore);
      window.removeEventListener("xinfu:unauthorized", expired);
    };
  }, []);

  useEffect(() => {
    if (!token) { setChecking(false); return; }
    let active = true;
    authApi.me(token).then(profile => {if (active) setUser(profile);}).catch(error => {
      if (!active) return;
      if (error.status === 401 || error.status === 403) {
        browserStorage.clearClinicalSession(); setToken(""); setUser(null);
      } else setProfileUnavailable(true);
    }).finally(() => {if (active) setChecking(false);});
    return () => { active = false; };
  }, [token]);

  function saveView(next, url, replace = false) {
    const state = {xinfuWorkspace:true, view:historyView(next), returnable:!replace || Boolean(window.history.state?.returnable)};
    if (replace) window.history.replaceState(state, "", url);
    else window.history.pushState(state, "", url);
    setWorkspaceView(next);
  }

  function setView(next) {
    if (next.type === "case") {
      const params = new URLSearchParams({case:next.id});
      if (next.tab) params.set("tab", next.tab);
      if (next.material) params.set("material", next.material);
      if (next.assistant) params.set("assistant", "1");
      return saveView(next, "#encounter?" + params);
    }
    const urls = {
      clinical:"#workbench", admin:"#management", assistant:"#case-assistant",
      assistantPicker:"#case-assistant/select",
      newCase:"#outpatient/new" + (next.assistant ? "?from=assistant" : ""), documents:"#documents",
      document:"#document?" + new URLSearchParams({id:next.id}),
      knowledge:next.graph ? graphUrl(next.graph) : "#" + (next.section || "overview"),
    };
    return saveView(next, urls[next.type] ?? "#workbench");
  }

  function closeView() {
    if (window.history.state?.returnable) window.history.back();
    else setView({type:"clinical"});
  }

  function changeGraph(patch, replace = false) {
    const graph = {...view.graph, ...patch};
    if (!replace) window.history.replaceState({...window.history.state, xinfuWorkspace:true, view:historyView(view)}, "");
    saveView({type:"knowledge", graph}, graphUrl(graph), replace);
  }

  async function logout() {
    try { await authApi.logout(token); } catch { /* Clear the local session even if the server is unavailable. */ }
    if (!isTrialSession()) window.history.replaceState(null, "", window.location.pathname);
    browserStorage.clearClinicalSession(); setToken(""); setUser(null);
  }

  if (checking) return <div className="app-loading"><BrandMark size={54}/><LoaderCircle className="spin"/></div>;
  if (token && profileUnavailable) return <main className="boot-screen"><div>
    <h1>信肤</h1><p>暂时无法连接工作台。</p>
    <button onClick={() => window.location.reload()}>重新连接</button>
    {isTrialSession() && <button onClick={logout}>退出体验</button>}
  </div></main>;
  if (!token || !user) return <ReturnToWebsite/>;
  return <div className="app-shell">
    <WorkspaceNavigation open={menuOpen} activeView={view.type} user={user}
      onToggle={() => setMenuOpen(value => !value)}
      onWorkspace={type => {setView({type}); setMenuOpen(false);}}
      onLogout={logout}/>
    {menuOpen && <button type="button" className="shell-nav-scrim" aria-label="关闭侧栏" onClick={() => setMenuOpen(false)}/>}
    <section className="chat-stage">
      <WorkspaceDrawer token={token} rarePackages={rarePackages}
        view={view} onClose={closeView} onOpen={setView} onGraph={changeGraph}
        onTab={section => setView({type:"knowledge", section})}/>
    </section>
  </div>;
}
