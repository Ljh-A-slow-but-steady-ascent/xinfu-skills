import { useEffect, useRef, useState } from "react";
import { BookOpen, ChevronLeft, ChevronRight, CircleAlert, FileText, LoaderCircle, Search, X } from "lucide-react";
import PublishedCitation, { PASSAGE_TYPES } from "./PublishedCitation";
import { request } from "./api";

const CATEGORIES = {
  medlineplus:"MedlinePlus 皮肤病资料", health_topics:"健康主题", genetics:"遗传性皮肤病",
  guideline_summary:"指南摘要", literature_full_text:"文献全文", literature_abstract:"文献摘要",
  public_document:"公开文档",
};
const PAGE_SIZE = 24;

export default function KnowledgeLibrary({ token, initialCategory = "" }) {
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [source, setSource] = useState("");
  const [category, setCategory] = useState(initialCategory);
  const [data, setData] = useState(null);
  const [active, setActive] = useState(null);
  const [chosen, setChosen] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadingItem, setLoadingItem] = useState(false);
  const [error, setError] = useState("");
  const [itemError, setItemError] = useState("");
  const [attempt, retry] = useState(0);
  const [page, setPage] = useState(0);
  const pending = useRef(null);
  const detail = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({query:submitted, source, category});
    setLoading(true);
    setError("");
    setPage(0);
    request(`/v1/knowledge/items?${params}`, {signal:controller.signal}, token)
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(() => { if (!controller.signal.aborted) setError("暂时无法读取资料。"); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [token, submitted, source, category, attempt]);
  useEffect(() => () => pending.current?.abort(), [token]);
  useEffect(() => {
    if (active && window.matchMedia("(max-width: 940px)").matches)
      detail.current?.scrollIntoView({block:"start"});
  }, [active]);

  async function openItem(item) {
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setLoadingItem(true);
    setItemError("");
    try {
      const version = data.index_version ? "?" + new URLSearchParams({index_version:data.index_version}) : "";
      const value = await request(`/v1/knowledge/items/${encodeURIComponent(item.document_id)}${version}`,
        {signal:controller.signal}, token);
      if (controller.signal.aborted) return;
      setActive(value);
      setChosen("");
    } catch {
      if (!controller.signal.aborted) setItemError("这份资料暂时无法打开。");
    } finally {
      if (!controller.signal.aborted) setLoadingItem(false);
    }
  }

  function closeDetail() {
    pending.current?.abort();
    setLoadingItem(false);
    setActive(null);
    setChosen("");
  }

  const rows = data?.items || [];
  const pages = Math.ceil(rows.length / PAGE_SIZE);
  return <section className={`kb-items knowledge-library ${active ? "has-detail" : ""}`}>
    <header className="knowledge-section-heading">
      <h2>资料库</h2>
    </header>
    <form className="kb-list-toolbar" onSubmit={event => {event.preventDefault(); setSubmitted(query.trim());}}>
      <label className="kb-search"><Search size={16}/>
        <input type="search" aria-label="搜索资料" value={query} maxLength={300}
          onChange={event => {setQuery(event.target.value); if (!event.target.value) setSubmitted("");}}
          placeholder="例如 色素性干皮病、湿疹、ORPHA:910"/>
      </label>
      <select aria-label="资料类型" value={category} onChange={event => setCategory(event.target.value)}>
        <option value="">全部类型</option>
        {Object.entries(CATEGORIES).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select>
      <select aria-label="资料来源" value={source} onChange={event => setSource(event.target.value)}>
        <option value="">全部来源</option>
        {data?.sources.map(name => <option key={name} value={name}>{name}</option>)}
      </select>
      <button className="kb-soft-button" type="submit" disabled={loading}><Search size={15}/>查找</button>
    </form>
    {error && <div className="knowledge-state state-error" role="alert"><CircleAlert size={17}/>
      {error}<button onClick={() => retry(n => n + 1)}>重试</button></div>}
    {itemError && <p role="alert">{itemError}</p>}
    <div className="knowledge-reading-layout">
      <div className="library-results" aria-busy={loading || loadingItem}>
        <div className="kb-item-list">
          {loading && !data ? <div className="knowledge-state" role="status"><LoaderCircle className="spin" size={18}/>正在读取资料…</div>
            : rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map(item =>
              <button className={`kb-item-row ${item.document_id === active?.document_id ? "selected" : ""}`}
                type="button" key={item.document_id} onClick={() => openItem(item)}>
                <span className="kb-item-icon"><FileText size={17}/></span>
                <span><strong>{item.title}</strong><small>
                  {[item.source, item.year].filter(Boolean).join(" · ")}
                </small></span>
                <em>{CATEGORIES[item.collection] || PASSAGE_TYPES[item.source_kind] || ""}</em>
                <ChevronRight size={15}/>
              </button>)}
          {data && !rows.length && !loading && <div className="knowledge-empty"><BookOpen size={24}/>
            <h3>没有找到相关资料</h3></div>}
        </div>
        {pages > 1 && <nav className="knowledge-library-pages" aria-label="资料分页">
          <button type="button" className="kb-soft-button" disabled={page === 0} onClick={() => setPage(n => n - 1)}><ChevronLeft size={15}/>上一页</button>
          <span>{page + 1} / {pages}</span>
          <button type="button" className="kb-soft-button" disabled={page + 1 === pages} onClick={() => setPage(n => n + 1)}>下一页<ChevronRight size={15}/></button>
        </nav>}
      </div>
      {active && <aside className="kb-item-detail" ref={detail} aria-label="资料详情">
        <header className="kb-detail-head">
          <div><span>{[active.source, active.year].filter(Boolean).join(" · ")}</span><h3>{active.title}</h3></div>
          <button type="button" aria-label="关闭资料详情" onClick={closeDetail}><X size={17}/></button>
        </header>
        {chosen ? <>
          <button type="button" className="kb-soft-button chunk-back" onClick={() => setChosen("")}><ChevronLeft size={15}/>文档片段目录</button>
          <PublishedCitation inline token={token} chunkId={chosen} indexVersion={active.index_version} onSelectChunk={setChosen}/>
        </> : <>
          <div className="kb-chunk-list">
            {active.chunks.map((chunk) => active.index_version ? <button type="button" key={chunk.id}
              className="library-chunk-row" onClick={() => setChosen(chunk.id)}>
              <span>{chunk.section || "正文"}<small>{[chunk.page, {table:"表格", image:"图版", equation:"公式"}[chunk.modality]].filter(Boolean).join(" · ")}</small></span>
              <ChevronRight size={14}/>
            </button> : <article key={chunk.id}><span>{chunk.section}</span><p>{chunk.content}</p></article>)}
          </div>
          {/^https?:\/\//i.test(active.source_url || "") && <a className="knowledge-original-link"
            href={active.source_url} target="_blank" rel="noreferrer">打开来源原文<ChevronRight size={14}/></a>}
        </>}
      </aside>}
    </div>
  </section>;
}
