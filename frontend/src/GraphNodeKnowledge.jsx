import React, { useEffect, useState } from "react";
import { ArrowLeft, ArrowUpRight, BookOpen, FileText } from "lucide-react";
import { request } from "./api";
import PublishedCitation, { PASSAGE_TYPES } from "./PublishedCitation";
import { KIND } from "./graph/terms";
import "./graph/node-knowledge.css";

function Source({ source }) {
  return <>
    <strong>{source.title}</strong>
    {source.locator && <small>{source.locator}</small>}
    {source.summary && <p>{source.summary}</p>}
    {source.quote && <blockquote>{source.quote}</blockquote>}
    {/^https?:\/\//i.test(source.url || "") && <a href={source.url} target="_blank" rel="noreferrer">
      打开来源 <ArrowUpRight size={13}/>
    </a>}
  </>;
}

function PassageCards({ rows, onRead }) {
  return <ul className="kg-passage-cards">
    {rows.map(row => <li key={row.id}>
      <div><span className="kg-doc-type">{PASSAGE_TYPES[row.source_kind] || "参考资料"}</span>
        <strong>{row.title}</strong><small>{[row.citation.organization,row.citation.section,row.citation.page].filter(Boolean).join(" · ")}</small></div>
      <button onClick={() => onRead(row.id)} aria-label={"读取片段 · " + row.title}><FileText size={15}/>读取片段</button>
    </li>)}
  </ul>;
}

export default function GraphNodeKnowledge({ entity, version, token, onExplore }) {
  const [profile, setProfile] = useState(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [chunkId, setChunkId] = useState("");
  const [readIndex, setReadIndex] = useState("");
  const [related, setRelated] = useState(null);
  const [relatedError, setRelatedError] = useState("");
  const [search, setSearch] = useState(0);
  const path = "/v1/knowledge/graph/entities/" + encodeURIComponent(entity.id) + "/knowledge";

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    request(path + "?" + new URLSearchParams({version}), {signal:controller.signal}, token)
      .then(value => { if (!controller.signal.aborted) setProfile(value); })
      .catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [path, version, token, retry]);

  useEffect(() => {
    if (!search) return;
    const controller = new AbortController();
    setRelatedError("");
    setRelated(null);
    request(path + "?" + new URLSearchParams({version,related:"true"}), {signal:controller.signal}, token)
      .then(value => { if (!controller.signal.aborted) setRelated(value); })
      .catch(error => { if (!controller.signal.aborted) setRelatedError(error.message); });
    return () => controller.abort();
  }, [path, version, token, search]);

  const item = profile?.entity || entity;
  const body = item.summary;
  const read = (id, indexVersion = profile.index_version) => { setChunkId(id); setReadIndex(indexVersion); };
  return <section className="kg-node-knowledge" aria-label="条目资料">
    <header><h4>{item.name}</h4>
      <div className="kg-node-eyebrow"><BookOpen size={15} aria-hidden="true"/><span>{KIND[item.kind] || "条目"}</span><span>{item.id}</span></div>
      {item.english && item.english !== item.name && <small>{item.english}</small>}
    </header>
    {chunkId ? <div className="kg-node-reading">
      <button onClick={() => setChunkId("")}><ArrowLeft size={15}/>返回条目资料</button>
      <PublishedCitation inline token={token} chunkId={chunkId} indexVersion={readIndex} onSelectChunk={setChunkId}/>
    </div> : <>
      {body && <p className="kg-node-summary">{body}</p>}
      {onExplore && <button onClick={onExplore}>以此条目为中心 <ArrowUpRight size={13}/></button>}
      {error && <p role="alert">{error} <button onClick={() => setRetry(i => i+1)}>重试</button></p>}
      {!profile && !error && <p role="status">正在读取条目资料…</p>}
      {profile && <>
        {profile.passages.length > 0 && <div className="kg-node-section"><h5>已关联资料</h5><PassageCards rows={profile.passages} onRead={read}/></div>}
        {profile.sources.length > 0 && <details className="kg-node-section kg-node-sources">
          <summary>条目来源 · {profile.sources.length} 项</summary>
          {profile.sources.map(source => <article key={source.id}><Source source={source}/></article>)}
        </details>}
        {profile.relations.length > 0 && <details className="kg-node-section kg-node-sources"
          open={!profile.passages.length && !profile.sources.length ? true : undefined}>
          <summary>关系出处 · {profile.relations.length} 项</summary>
          {profile.relations.map(item => <article key={item.edge_id}>
            <p className="kg-node-direction">{item.subject} → {item.relation} → {item.object}</p>
            <Source source={item.source}/>
            {item.chunk_id && <button onClick={() => read(item.chunk_id)}>读取关系出处片段</button>}
          </article>)}
        </details>}
        <div className="kg-node-section">
          <button disabled={search > 0 && !related && !relatedError} onClick={() => setSearch(i => i+1)}>
            {search > 0 && !related && !relatedError ? "正在检索…" : relatedError ? "重试检索" : "检索更多相关资料"}
          </button>
          {relatedError && <p role="alert">{relatedError}</p>}
          {related && <><h5>检索相关资料</h5>
            {related.related_passages.length > 0
              ? <PassageCards rows={related.related_passages} onRead={id => read(id, related.index_version)}/>
              : <p role="status">没有找到新的相关片段。</p>}
          </>}
        </div>
      </>}
    </>}
  </section>;
}
