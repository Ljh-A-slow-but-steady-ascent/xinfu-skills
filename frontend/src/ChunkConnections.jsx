import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { ChevronRight, GitBranch } from "lucide-react";
import { request } from "./api";
import { KIND } from "./graph/terms";
import "./graph/atlas.css";
import "./chunk-connections.css";

const GraphCanvas = lazy(() => import("./graph/GraphCanvas"));
const typeOf = node => ({image:"figure", table:"table"})[node.modality] || "passage";

export default function ChunkConnections({ token, chunkId, indexVersion, onSelectChunk, open, onOpen }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [active, setActive] = useState("");
  const [attempt, retry] = useState(0);

  useEffect(() => {
    if (!open || data) return;
    const controller = new AbortController();
    const params = new URLSearchParams({index_version:indexVersion, include_graph:"true"});
    request(`/v1/knowledge/chunks/${encodeURIComponent(chunkId)}?${params}`, {signal:controller.signal}, token)
      .then(value => setData(value.chunk_graph))
      .catch(() => { if (!controller.signal.aborted) setError("暂时无法读取片段关系。"); });
    return () => controller.abort();
  }, [open, data, chunkId, indexVersion, token, attempt]);

  const graph = useMemo(() => {
    if (!data?.edges.length) return null;
    const root = data.nodes[0];
    const edges = data.edges.map((edge, index) => ({
      ...edge, id:String(index), subject:edge.source, object:edge.target, undirected:true,
      relation:edge.relations[0].label,
    }));
    const nodes = data.nodes.map(node => ({
      ...node, kind:typeOf(node),
      name:node.document_id === root.document_id
        ? `${KIND[typeOf(node)]} ${node.chunk_index + 1}` : node.title,
      degree:edges.filter(edge => edge.source === node.id || edge.target === node.id).length,
    }));
    return {nodes, edges, center:nodes[0], mode:"local"};
  }, [data]);
  const edges = graph?.edges.filter(edge => active ? edge.id === active : edge.source === chunkId || edge.target === chunkId) || [];
  const navigate = id => { if (id !== chunkId) onSelectChunk(id); };

  return <details className="chunk-connections" open={open} onToggle={event => onOpen(event.currentTarget.open)}>
    <summary><GitBranch size={16}/>片段关系{graph && <span>{graph.nodes.length} 个片段 · {graph.edges.length} 条连接</span>}</summary>
    {open && (error ? <p role="alert">{error} <button onClick={() => {setError(""); retry(n => n + 1);}}>重试</button></p>
      : !data ? <p role="status">正在查找片段关系…</p>
      : !graph ? <p>此片段暂无已记录的连接。</p>
      : <>
        <Suspense fallback={<p role="status">正在绘制片段关系…</p>}>
          <GraphCanvas graph={graph} scope={chunkId} node={chunkId} edge={active}
            onNode={navigate} onExplore={navigate} onView={() => {}}
            onEdge={id => setActive(current => current === id ? "" : id)}/>
        </Suspense>
        <ul className="chunk-connection-list">
          {edges.map(edge => <li key={edge.id}>
            <div>
              {edge.relations.map(item => <small key={item.kind + item.via}>{item.label}</small>)}
            </div>
            {[edge.source, edge.target].filter(id => id !== chunkId).map(id => {
              const node = graph.nodes.find(item => item.id === id);
              return <button type="button" key={id} onClick={() => navigate(id)}>
                <span><strong>{node.title}</strong><small>{[node.section, node.page, KIND[node.kind]].filter(Boolean).join(" · ")}</small></span>
                <ChevronRight size={15}/>
              </button>;
            })}
          </li>)}
        </ul>
      </>)}
  </details>;
}
