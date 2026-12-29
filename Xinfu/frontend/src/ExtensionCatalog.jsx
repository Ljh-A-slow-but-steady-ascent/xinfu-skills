import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft, ArrowRight, BookOpen, Check, ChevronRight, ClipboardList, Copy, Dna, Download,
  ExternalLink, FileText, Globe, Layers3, LoaderCircle, Plus, Plug, ScanLine, Search, Settings2, Upload, X,
} from "lucide-react";
import { fetchBlob, request } from "./api";
import "./extension-catalog.css";

const TABS = [
  { id:"plugins", label:"插件", icon:Plug },
  { id:"skills", label:"Skills", icon:Layers3 },
  { id:"public-access", label:"公网访问", icon:Globe },
  { id:"services", label:"服务与配置", icon:Settings2 },
];
const GROUPS = [["clinical","就诊工具"], ["evidence","医学证据"], ["other","其他"]];
const ICONS = {clipboard:ClipboardList, scan:ScanLine, book:BookOpen, dna:Dna, file:FileText};
const API = "/v1/extensions";
const EMPTY = {plugins:[], skills:[]};
const LAUNCH = {
  case:{label:"就诊记录", view:{type:"clinical"}},
  visual:{label:"材料与病灶", caseTab:"materials"},
  evidence:{label:"医学知识库", view:{type:"knowledge", graph:{}}},
  phenotype:{label:"线索与依据", caseTab:"phenotypes"},
  "encounter-review":{label:"病历与材料", caseTab:"note"},
  "lesion-analysis":{label:"材料与病灶", caseTab:"materials"},
  "case-evidence":{label:"线索与依据", caseTab:"phenotypes"},
  "phenotype-review":{label:"表型核对", caseTab:"phenotypes"},
};

const entryKey = ({kind,id}) => `${kind}/${id}`;
const listing = (data) => ({
  plugins:Object.entries(data.plugins || {}).map(([id, item]) => ({
    id, ...item.catalog, kind:"plugins", toolIds:item.tool_ids,
  })),
  skills:Object.entries(data.skills || {}).map(([id, item]) => ({
    id, ...item, kind:"skills", toolIds:item.tools,
  })),
});

function Glyph({ entry, large = false }) {
  const Icon = ICONS[entry.icon] || Plug;
  return <span className={`ext-glyph ext-glyph-${entry.icon || "default"}${large ? " large" : ""}`} aria-hidden="true"><Icon/></span>;
}

function CaseChooser({ token, onChoose, onNew }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(false);
  const [query, setQuery] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    request("/v1/cases", {signal:controller.signal}, token)
      .then((value) => { if (!controller.signal.aborted) setRows(value); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [token]);
  const filtered = (rows || []).filter(row => [row.patient_name,row.outpatient_no,row.case_id].join(" ").includes(query.trim()));
  return <section className="ext-detail-section">
    <div className="ext-section-head"><h3>选择就诊</h3><button className="ext-plain" onClick={onNew}><Plus size={16}/>新建就诊</button></div>
    {rows?.length > 0 && <label className="ext-search"><Search size={16}/><input type="search" aria-label="搜索就诊" value={query}
      placeholder="姓名或就诊号" onChange={event => setQuery(event.target.value)}/></label>}
    {error ? <p role="alert">无法读取就诊记录</p> : !rows ? <p role="status">正在读取就诊…</p> : !filtered.length ? <p>暂无匹配的就诊</p> :
      <ul className="ext-related ext-visit-list">{filtered.map(row => <li key={row.case_id}>
        <button onClick={() => onChoose(row.case_id)}><Glyph entry={{icon:"clipboard"}}/><span>{row.patient_name || row.case_id}
          {row.outpatient_no && <small>{row.outpatient_no}</small>}</span><ChevronRight size={16}/></button>
      </li>)}</ul>}
  </section>;
}

function Detail({ entry, entries, token, installed, working, message, choosing, onClose, onBack, onSelect, onAction, onNew, onChoose }) {
  const dialog = useRef(null), title = useRef(null);
  useEffect(() => {
    if (entry && !dialog.current.open) dialog.current.showModal();
    if (!entry && dialog.current.open) dialog.current.close();
    if (entry) title.current.focus();
  }, [entry]);

  const isPlugin = entry?.kind === "plugins";
  const related = entry
    ? entries[isPlugin ? "skills" : "plugins"].filter(item => item.toolIds.some(id => entry.toolIds.includes(id)))
    : [];
  const target = entry && LAUNCH[entry.id];
  return <dialog ref={dialog} className="extension-detail" aria-labelledby="extension-detail-title" onCancel={onClose}>
    {entry && <div className="ext-detail-body">
      <div className="extension-detail-bar">
        <button type="button" className="ext-plain" onClick={onBack}><ArrowLeft size={16}/>返回</button>
        <button type="button" className="ext-icon-button" aria-label="关闭扩展详情" onClick={onClose}><X size={19}/></button>
      </div>
      <header className="ext-detail-heading">
        <Glyph entry={entry} large/>
        <h2 id="extension-detail-title" tabIndex={-1} ref={title}>{entry.name}</h2>
        <div className="ext-detail-actions">
          <button type="button" className="ext-action" disabled={working} onClick={() => onAction(entry,"download")}><Download size={16}/>下载</button>
          <button type="button" className="ext-action primary" disabled={working || (installed && !target)}
            onClick={() => onAction(entry,installed ? "open" : "add")}>
            {working ? <LoaderCircle className="spin" size={16}/> : installed ? <ArrowRight size={16}/> : <Plus size={16}/>}
            {installed ? "打开" : "添加"}
          </button>
        </div>
      </header>
      {message && <div className="ext-notice" role="status">{message}</div>}
      {choosing ? <CaseChooser token={token} onChoose={onChoose} onNew={onNew}/> : <>
        {target && <div className={`ext-launch-art ext-launch-${entry.icon}`}>
          <div className="ext-launch-emblem"><Glyph entry={entry} large/></div>
          <button type="button" className="ext-launch-link" onClick={() => onAction(entry,installed ? "open" : "add")} disabled={working}>
            <span>{target.label}</span>{installed ? <ArrowRight size={18}/> : <Plus size={18}/>}
          </button>
        </div>}
        {related.length > 0 && <section className="ext-detail-section">
          <h3>{isPlugin ? "关联 Skills" : "所用插件"}</h3>
          <ul className="ext-related">{related.map(item => <li key={item.id}>
            <button onClick={() => onSelect(item)}><Glyph entry={item}/><span>{item.name}</span><ChevronRight size={16}/></button>
          </li>)}</ul>
        </section>}
        {installed && <button type="button" className="ext-plain ext-remove" disabled={working} onClick={() => onAction(entry,"remove")}>移出工作台</button>}
      </>}
    </div>}
  </dialog>;
}
function Services({ onOpen }) {
  return <>
    <section className="ext-group" aria-labelledby="ext-service-actions">
      <h2 id="ext-service-actions">管理入口</h2>
      <div className="ext-grid">
        <button className="ext-entry" onClick={() => onOpen({type:"knowledge",section:"publications"})}>
          <Glyph entry={{icon:"book"}}/>
          <span className="ext-entry-text"><strong>文献解析与发布</strong></span>
          <ArrowRight className="ext-entry-arrow" size={17}/>
        </button>
        <button className="ext-entry" onClick={() => onOpen({type:"knowledge",section:"training"})}>
          <Glyph entry={{icon:"scan"}}/>
          <span className="ext-entry-text"><strong>训练观察</strong></span>
          <ArrowRight className="ext-entry-arrow" size={17}/>
        </button>
      </div>
    </section>
  </>;
}

function PublicAccess({ url }) {
  const field = useRef(null);
  const [message, setMessage] = useState("");
  if (!url) return <p className="ext-empty">当前实例尚未配置公网入口。</p>;

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setMessage("已复制公网地址");
    } catch {
      field.current?.focus();
      field.current?.select();
      setMessage("地址已选中，可手动复制");
    }
  }

  return <section className="ext-access" aria-labelledby="ext-public-url">
    <label id="ext-public-url" htmlFor="workspace-public-url"><Globe size={17}/>公网 HTTPS 地址</label>
    <input id="workspace-public-url" ref={field} value={url} readOnly onFocus={event => event.target.select()}/>
    <div className="ext-access-actions">
      <a href={url} target="_blank" rel="noreferrer"><ExternalLink size={16}/>打开公网工作台</a>
      <button type="button" onClick={copy}><Copy size={16}/>复制链接</button>
      <span role="status">{message}</span>
    </div>
  </section>;
}

export default function ExtensionCatalog({ token, onOpen }) {
  const [tab, setTab] = useState("plugins");
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [entries, setEntries] = useState(EMPTY);
  const [installed, setInstalled] = useState(new Set());
  const [publicUrl, setPublicUrl] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [working, setWorking] = useState("");
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const [trail, setTrail] = useState([]);
  const [choosing, setChoosing] = useState(false);
  const filePicker = useRef(null);
  const entry = trail.at(-1);

  useEffect(() => {
    const controller = new AbortController();
    const options = {signal:controller.signal};
    setLoading(true);
    setError("");
    Promise.all([request(API, options, token), request(API+"/installed", options, token)]).then(([data, saved]) => {
      if (controller.signal.aborted) return;
      setEntries(listing(data));
      setInstalled(new Set(saved.map(entryKey)));
      setPublicUrl(data.public_url);
    }).catch(() => {
      if (!controller.signal.aborted) setError("无法读取市场");
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [token, revision]);

  const tabs = TABS;
  const current = tabs.find(item => item.id === tab) || tabs[0];
  const browsing = current.id === "plugins" || current.id === "skills";
  const search = query.trim().toLocaleLowerCase();
  const filtered = (entries[current.id] || []).filter(item =>
    (filter==="all" || installed.has(entryKey(item))) && [item.name,item.description].join(" ").toLocaleLowerCase().includes(search));

  function selectTab(id) {
    setTab(id);
    setFilter("all");
    setQuery("");
    setMessage("");
  }
  function detail(item, append = false) {
    setChoosing(false);
    setMessage("");
    setTrail(current => append ? [...current,item] : [item]);
  }
  function close() {
    setTrail([]);
    setChoosing(false);
    setMessage("");
  }
  function back() {
    if (choosing) { setChoosing(false); return; }
    if (trail.length > 1) { setTrail(current => current.slice(0,-1)); setMessage(""); return; }
    close();
  }
  function openView(view) {
    close();
    onOpen(view);
  }
  function launch(item) {
    const target = LAUNCH[item.id];
    if (target?.caseTab) {
      if (entry?.id !== item.id) detail(item);
      setChoosing(true);
    } else if (target?.view) openView(target.view);
  }

  async function action(item, operation) {
    if (operation === "open") {
      if (installed.has(entryKey(item))) launch(item);
      return;
    }
    setMessage("");
    const key = entryKey(item);
    const path = `${item.kind}/${encodeURIComponent(item.id)}`;
    setWorking(key);
    try {
      if (operation === "download") {
        const blob = await fetchBlob(API+"/package/"+path, token);
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = item.id+".xinfu.json";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      } else {
        const adding = operation === "add";
        await request(API+"/installed/"+path, {method:adding ? "PUT" : "DELETE"}, token);
        setInstalled(current => {
          const next = new Set(current);
          if (adding) next.add(key);
          else next.delete(key);
          return next;
        });
        setMessage(adding ? "已添加" : "已移出工作台");
      }
    } catch {
      setMessage(operation === "download" ? "下载失败，请重试" : "操作失败，请重试");
    } finally { setWorking(""); }
  }

  async function importPackage(file) {
    if (!file || loading || error || working) return;
    setWorking("import");
    setMessage("");
    try {
      if (file.size > 65536) throw new Error();
      const body = JSON.stringify(JSON.parse(await file.text()));
      const result = await request(API+"/import", {method:"POST",body}, token);
      setInstalled(current => new Set([...current,entryKey(result)]));
      selectTab(result.kind);
      setMessage("已添加");
    } catch {
      setMessage("无法导入此扩展包");
    } finally { setWorking(""); }
  }

  return <div className="extension-catalog">
    <header className="ext-header">
      <h1>插件市场</h1>
      {browsing && <div className="ext-toolbar">
        <label className="ext-search"><Search size={17} aria-hidden="true"/>
          <input type="search" aria-label={`搜索${current.label}`} placeholder={`搜索${current.label}`}
            value={query} onChange={event => setQuery(event.target.value)}/>
        </label>
        <button type="button" className="ext-action" disabled={loading || Boolean(error || working)} onClick={() => filePicker.current?.click()}><Upload size={16}/>导入</button>
        <input hidden ref={filePicker} type="file" accept=".json,application/json" disabled={loading || Boolean(error || working)}
          onChange={event => { importPackage(event.target.files?.[0]); event.target.value=""; }}/>
      </div>}
    </header>
    <nav className="ext-tabs" aria-label="扩展分类">{tabs.map(({id,label,icon:Icon}) => (
      <button key={id} aria-current={current.id===id ? "page" : undefined} onClick={() => selectTab(id)}><Icon size={16}/>{label}</button>
    ))}</nav>
    <div className="ext-body" aria-busy={loading}>
      {error && <div className="ext-error" role="alert">{error}<button onClick={() => setRevision(value => value+1)}>重试</button></div>}
      {!entry && message && <div className="ext-notice" role="status">{message}</div>}
      {loading ? <p className="ext-empty" role="status">正在读取市场…</p> : !error && <>
        {current.id==="services" && <Services onOpen={onOpen}/>}
        {current.id==="public-access" && <PublicAccess url={publicUrl}/>}
        {browsing && <>
          <div className="ext-filter" aria-label="添加状态">
            <button aria-pressed={filter==="all"} onClick={() => setFilter("all")}>全部</button>
            <button aria-pressed={filter==="installed"} onClick={() => setFilter("installed")}>已添加</button>
          </div>
          {!filtered.length && <p className="ext-empty">{search ? "未找到匹配的条目" : "暂无条目"}</p>}
          {GROUPS.map(([group,label]) => {
            const rows = filtered.filter(item => item.category===group || (group==="other" && !GROUPS.some(([id]) => item.category===id)));
            return rows.length > 0 && <section className="ext-group" key={group}>
              <h2>{label}</h2>
              <ul className="ext-grid">{rows.map(item => {
                const key = entryKey(item);
                const added = installed.has(key);
                return <li key={key} className="ext-list-item">
                  <button type="button" className="ext-list-detail" onClick={() => detail(item)}>
                    <Glyph entry={item}/><strong>{item.name}</strong>
                  </button>
                  <button type="button" className="ext-list-action" title={added ? "打开" : "添加"} aria-label={`${added ? "打开" : "添加"}${item.name}`}
                    disabled={Boolean(working) || (added && !LAUNCH[item.id])} onClick={() => action(item,added ? "open" : "add")}>
                    {working===key ? <LoaderCircle className="spin" size={17}/> : added ? <ArrowRight size={17}/> : <Plus size={19}/>}
                  </button>
                  {added && <Check className="ext-installed-mark" size={13} aria-hidden="true"/>}
                </li>;
              })}</ul>
            </section>;
          })}
        </>}
      </>}
    </div>
    <Detail entry={entry} entries={entries} token={token} installed={entry && installed.has(entryKey(entry))} choosing={choosing}
      working={Boolean(working)} message={message} onClose={close} onBack={back} onSelect={item => detail(item,true)}
      onChoose={id => openView({type:"case", id, tab:LAUNCH[entry.id].caseTab})}
      onNew={() => openView({type:"newCase"})} onAction={action}/>
  </div>;
}
