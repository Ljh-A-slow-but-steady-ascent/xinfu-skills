import React, { useEffect, useState } from "react";
import { request } from "./api";
import { LocalImage } from "./MaterialUpload";
import ChunkConnections from "./ChunkConnections";

export const PASSAGE_TYPES = {
  guideline_summary:"指南摘要", health_topic_summary:"健康主题", literature_full_text:"文献片段",
  literature_abstract:"文献摘要", public_document:"公开文档", source_summary:"来源摘要",
  literature_metadata:"文献题录", local_rule:"本地资料",
};

export function LocalCitationLink({ href, children }) {
  function open(event) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
      return;
    event.preventDefault();
    window.history.pushState({ returnable: true }, "", href);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }
  return (
    <a href={href} onClick={open}>
      {children}
    </a>
  );
}

export default function PublishedCitation({ token, chunkId, indexVersion, onSelectChunk, inline = false }) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [graphOpen, setGraphOpen] = useState(false);
  const loadNeighbors = Boolean(onSelectChunk && indexVersion);
  useEffect(() => {
    const controller = new AbortController();
    setResult(null);
    setError("");
    const version = new URLSearchParams({ index_version: indexVersion || "" });
    if (loadNeighbors) version.set("include_neighbors", "true");
    request(
      `/v1/knowledge/chunks/${encodeURIComponent(chunkId)}?${version}`,
      { signal: controller.signal },
      token,
    )
      .then(setResult)
      .catch((err) => {
        if (err.name !== "AbortError") setError(err.message);
      });
    return () => controller.abort();
  }, [token, chunkId, indexVersion, loadNeighbors]);
  if (error)
    return (
      <p role="alert" className="kg-error">
        {error}
      </p>
    );
  if (!result)
    return (
      <p role="status" className="kg-subtle">
        正在读取引用原文…
      </p>
    );
  return (
    <section className={inline ? "kg-inline-citation" : "kb-panel kg-rag"} aria-label="资料片段">
      <h3>{result.title}</h3>
      <p className="kg-subtle">
        {[PASSAGE_TYPES[result.source_kind], result.citation?.section, result.citation?.page]
          .filter(Boolean)
          .join(" · ")}
      </p>
      <dl className="kg-source-id">
        {result.citation?.version && <><dt>文档版本</dt><dd>{result.citation.version}</dd></>}
        {result.attribution && <><dt>资料来源</dt><dd>{result.attribution}</dd><dt>许可</dt><dd>{result.license}</dd></>}
      </dl>
      {result.asset_url && <LocalImage className="chunk-public-asset" url={result.asset_url} token={token} alt={result.citation?.section || result.title}/>}
      {result.table_rows?.length ? <div className="chunk-table"><table><tbody>
        {result.table_rows.map((row, i) => <tr key={i}>{row.map((cell, j) => i === 0
          ? <th key={j} scope="col">{cell}</th> : <td key={j}>{cell}</td>)}</tr>)}
      </tbody></table></div> : <blockquote className="kg-archived-excerpt">{result.content}</blockquote>}
      {loadNeighbors && <ChunkConnections key={indexVersion + ":" + chunkId} token={token} chunkId={chunkId}
        indexVersion={indexVersion} onSelectChunk={onSelectChunk} open={graphOpen} onOpen={setGraphOpen}/>}
      {onSelectChunk && result.neighbors?.length > 0 && <nav className="kg-chunk-pagination" aria-label="同文相邻片段">
        {result.neighbors.map(item => <button key={item.id} onClick={() => onSelectChunk(item.id)}>
          {item.direction === "previous" ? "上一片段" : "下一片段"}
        </button>)}
      </nav>}
      {/^https?:\/\//i.test(result.source || "") && (
        <a href={result.source} target="_blank" rel="noreferrer">
          打开原文网页
        </a>
      )}
    </section>
  );
}
