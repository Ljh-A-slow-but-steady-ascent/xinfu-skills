import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  BookOpen,
  GitBranch,
  LoaderCircle,
  Search,
} from "lucide-react";
import { request } from "./api";
import GraphNodeKnowledge from "./GraphNodeKnowledge";
import GraphCasePanel, { STATUS } from "./GraphCasePanel";
import GraphRagPanel from "./GraphRagPanel";
import GraphCanvas from "./graph/GraphCanvas";
import { KIND, RELATION } from "./graph/terms";
import "./knowledge-graph.css";
import "./graph/atlas.css";

const DEFAULT_CONTEXT = {};
function EvidenceSource({ source }) {
  if (!source) return null;
  return (
    <div className="kg-source">
      <div className="clinical-source-head">
        <h4>
          <BookOpen size={16} />
          {source.title}
        </h4>
        {source.url && (
          <a href={source.url} target="_blank" rel="noreferrer">
            查看原文
            <ArrowUpRight size={14} />
          </a>
        )}
      </div>
      {source.summary && <p>{source.summary}</p>}
      {source.quote && <blockquote lang="en">{source.quote}</blockquote>}
      <dl>
        <div>
          <dt>定位</dt>
          <dd>{source.locator}</dd>
        </div>
        <div>
          <dt>版本</dt>
          <dd>{source.version}</dd>
        </div>
      </dl>
    </div>
  );
}

export default function KnowledgeGraph({
  token,
  context = DEFAULT_CONTEXT,
  change,
  onCaseWrite,
  goBack,
}) {
  const {
    entityId = "",
    group = "",
    caseId = "",
    depth = 1,
    kind = "",
    relation = "",
    batches = {},
    offset = 0,
  } = context;
  const [query, setQuery] = useState(context.query || ""),
    [matches, setMatches] = useState(null);
  const [graph, setGraph] = useState(null),
    [source, setSource] = useState(null),
    [fault, setFault] = useState(""),
    [busy, setBusy] = useState(false);
  const [observations, setObservations] = useState([]),
    [sourceError, setSourceError] = useState("");
  const [reading, setReading] = useState(Boolean(context.nodeId));
  const knowledgePanel = useRef();
  const searchJob = useRef(),
    dataCache = useRef(new Map()),
    table = useRef();
  const byId = useMemo(
    () => Object.fromEntries((graph?.nodes || []).map((n) => [n.id, n])),
    [graph],
  );
  const known = useMemo(
    () => Object.fromEntries(observations.map((n) => [n.hpo_id, n])),
    [observations],
  );
  const edge = graph?.edges.find((e) => e.id === context.edgeId),
    node = byId[context.nodeId];
  const local = graph?.mode === "local",
    displayGroup = graph?.mode === "groups";
  const profileNode = node?.kind === "directory" ? null : node || (local ? graph.center : null);
  const showKnowledge = Boolean(reading && profileNode && !displayGroup);
  const related =
    edge ||
    graph?.edges.find(
      (e) => node && (e.subject === node.id || e.object === node.id),
    );
  const feature = [node?.id, edge?.object, edge?.subject, graph?.center?.id]
    .map((id) => byId[id])
    .find(
      (n) =>
        n?.kind === "phenotype" &&
        (n.metadata?.clinical_feature || n.metadata?.onset),
    );
  const sourceId =
    context.evidenceId ||
    edge?.evidence_id ||
    (!showKnowledge && !node && local ? graph.center?.metadata?.evidence_ids?.[0] : null);
  const routeVersion = context.version || "";
  const batchParam = Object.entries(batches)
    .sort()
    .map(([k, v]) => k + ":" + v)
    .join(",");
  const path = entityId
    ? "/v1/knowledge/graph/neighborhood/" +
      encodeURIComponent(entityId) +
      "?" +
      new URLSearchParams({
        depth,
        kind,
        relation,
        batches: batchParam,
        ...(routeVersion ? { version: routeVersion } : {}),
      })
    : "/v1/knowledge/graph/atlas?" + new URLSearchParams({ group, offset });
  const viewKey = graph
    ? graph.version +
      "/" +
      (graph.mode === "local" ? graph.center.id : graph.group?.id || "global")
    : "";
  useEffect(() => {
    const controller = new AbortController();
    setFault("");
    setBusy(true);
    const cache = dataCache.current;
    if (cache.has(path)) {
      setGraph(cache.get(path));
      setBusy(false);
      return;
    }
    request(path, { signal: controller.signal }, token)
      .then((data) => {
        if (!controller.signal.aborted) {
          cache.set(path, data);
          if (cache.size > 36) cache.delete(cache.keys().next().value);
          setGraph(data);
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) {
          setFault(e.message);
          setGraph(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [token, path]);
  useEffect(() => {
    setSource(null);
    setSourceError("");
    if (!sourceId) return;
    const abort = new AbortController(),
      version = routeVersion || graph?.version;
    request(
      "/v1/knowledge/graph/evidence/" +
        encodeURIComponent(sourceId) +
        (version ? "?version=" + encodeURIComponent(version) : ""),
      { signal: abort.signal },
      token,
    )
      .then((value) => {
        if (!abort.signal.aborted) setSource(value);
      })
      .catch((e) => {
        if (!abort.signal.aborted) setSourceError(e.message);
      });
    return () => abort.abort();
  }, [sourceId, routeVersion, graph?.version, token]);
  useEffect(() => () => searchJob.current?.abort(), []);
  useEffect(() => setReading(Boolean(context.nodeId)), [entityId, group, context.nodeId]);
  useEffect(() => {
    const panel = knowledgePanel.current;
    if (showKnowledge && panel && panel.getBoundingClientRect().top > window.innerHeight - 100) {
      panel.scrollIntoView({block:"start", behavior:"auto"});
    }
  }, [showKnowledge, profileNode?.id]);
  useEffect(() => {
    const el = table.current?.querySelector("tr.selected");
    if (!el) return;
    const box = table.current.getBoundingClientRect(),
      row = el.getBoundingClientRect();
    if (row.bottom > box.bottom || row.top < box.top)
      table.current.scrollTop += row.top - box.top - box.height * 0.35;
  }, [context.edgeId, context.nodeId, graph]);

  const blank = {
    nodeId: "",
    edgeId: "",
    evidenceId: "",
    depth: 1,
    batches: {},
    kind: "",
    relation: "",
    offset: 0,
    transform: null,
    query: "",
    group: "",
  };
  function navigate(patch) {
    setMatches(null);
    setQuery("");
    change({
      ...blank,
      ...patch,
      ...(context.packageId
        ? { candidateId: context.candidateId || entityId }
        : {}),
      previousGraph: true,
    });
  }
  function explore(id) {
    if (byId[id]?.kind === "group") {
      navigate({ entityId: "", group: id });
      return;
    }
    if (byId[id]?.kind === "directory") {
      navigate({ entityId: "" });
      return;
    }
    navigate({ entityId: id });
  }
  function selectNode(id) {
    if (byId[id]?.kind === "group") {
      explore(id);
      return;
    }
    if (byId[id]?.kind === "directory") {
      explore(id);
      return;
    }
    setReading(true);
    change({ nodeId: id, edgeId: "", evidenceId: "" }, true);
  }
  function selectEdge(id) {
    setReading(false);
    change({ edgeId: id, nodeId: "", evidenceId: "" }, true);
  }
  function filterBy(patch) {
    change(
      { ...patch, nodeId: "", edgeId: "", evidenceId: "", batches: {} },
      true,
    );
  }
  async function search(e, skip = 0) {
    e?.preventDefault();
    const q = query.trim();
    if (!q) {
      setMatches(null);
      return;
    }
    searchJob.current?.abort();
    const abort = new AbortController();
    searchJob.current = abort;
    try {
      const value = await request(
        "/v1/knowledge/graph/entities?" +
          new URLSearchParams({ query: q, limit: 12, offset: skip }),
        { signal: abort.signal },
        token,
      );
      if (abort.signal.aborted) return;
      const exact = value.items.filter((n) =>
        [n.id, n.name, n.english, ...(n.aliases || [])].some(
          (s) => s?.toLowerCase() === q.toLowerCase(),
        ),
      );
      if (!skip && exact.length === 1) explore(exact[0].id);
      else setMatches({ ...value, offset: skip });
    } catch (err) {
      if (!abort.signal.aborted) setFault(err.message);
    }
  }
  const candidate =
    context.candidateId || (context.packageId ? entityId : null);
  const visibleStatuses = new Set((graph?.nodes || []).map(({id}) => known[id]?.status));
  return (
    <div className="kg-workspace">
      <header className="clinical-heading">
        <div className="clinical-nav">
          <nav className="atlas-crumb" aria-label="图谱路径">
            <button
              aria-label="全局图"
              disabled={!entityId && !group}
              onClick={() => navigate({ entityId: "" })}
            >
              疾病目录
            </button>
            {(entityId || group) && (
              <>
                <span aria-hidden="true">/</span>
                <span>
                  {entityId
                    ? graph?.center?.kind === "disease"
                      ? "病种详情"
                      : "条目详情"
                    : "病种分组"}
                </span>
              </>
            )}
            {context.previousGraph && (
              <button
                className="atlas-back"
                onClick={goBack || (() => window.history.back())}
              >
                <ArrowLeft size={13} />
                上一视角
              </button>
            )}
          </nav>
        </div>
        <h1>
          {local
            ? graph.center.name
            : graph?.group?.name || (entityId ? "" : "罕见皮肤病目录")}
        </h1>
        {graph && (
          <p className="clinical-id">
            {local ? (
              <>
                <span>{graph.center.id}</span>
                <i />
                {KIND[graph.center.kind]}
              </>
            ) : displayGroup ? (
              `${graph.total} 个病种 · ${graph.groups.length} 个目录分组`
            ) : (
              `当前显示 ${graph.displayed_members} / ${graph.total} 个病种`
            )}
          </p>
        )}
        <form className="kg-search" onSubmit={search}>
          <Search size={16} />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="搜索图谱条目"
            placeholder="搜索全库病名、表型、别名或编号"
          />
          <button>搜索</button>
        </form>
      </header>
      {matches && (
        <section className="kg-directory kb-panel">
          <div className="kg-row-heading">
            <h3>全库搜索结果</h3>
            <button onClick={() => setMatches(null)}>收起结果</button>
          </div>
          <ul className="kg-directory-list">
            {matches.items.map((n) => (
              <li key={n.id}>
                <button onClick={() => explore(n.id)}>
                  <strong>{n.name}</strong>
                  <small>{n.id}</small>
                </button>
              </li>
            ))}
          </ul>
          {!matches.items.length && <p>没有匹配的条目</p>}
          {matches.offset || matches.next_offset != null ? (
            <div className="kg-pagination">
              <button
                disabled={!matches.offset}
                onClick={() => search(null, matches.offset - 12)}
              >
                上一页
              </button>
              <button
                disabled={matches.next_offset == null}
                onClick={() => search(null, matches.next_offset)}
              >
                下一页
              </button>
            </div>
          ) : null}
        </section>
      )}
      {fault && (
        <p className="kg-error" role="alert">
          {fault}
        </p>
      )}
      {busy && !graph && (
        <p className="kg-loading">
          <LoaderCircle size={15} className="spin" />
          正在读取关系…
        </p>
      )}
      {graph && (
        <section className="kb-panel kg-explorer" aria-label="图谱与关联表">
          {candidate && (
            <p className="kg-context" data-visual-candidate="true">
              图像候选 · {context.candidateLabel || candidate}
            </p>
          )}
          {local && graph.center.summary && (
            <details className="atlas-about">
              <summary>条目说明</summary>
              {graph.center.english && graph.center.english !== graph.center.name && <p>{graph.center.english}</p>}
              <p>{graph.center.summary}</p>
            </details>
          )}
          <div className="kg-columns">
            <div className="kg-visual">
              <div className="clinical-toolbar">
                <div className="clinical-section-title">
                  <h3>关系图</h3>
                  <span>
                    {graph.nodes.length} 个节点 · {graph.edges.length} 条
                    {displayGroup ? "连线" : "关系"}
                  </span>
                </div>
                {local && (
                  <div className="kg-view-filters">
                    <div className="kg-button-group">
                      {[1, 2].map((n) => (
                        <button
                          key={n}
                          aria-pressed={depth === n}
                          onClick={() => change({ depth: n }, true)}
                        >
                          {n === 1 ? "一跳" : "两跳"}
                        </button>
                      ))}
                    </div>
                    <label>
                      节点类型
                      <select
                        value={kind}
                        onChange={(e) => filterBy({ kind: e.target.value })}
                      >
                        <option value="">全部节点</option>
                        {["disease", "phenotype", "label", "category"].map(
                          (k) => (
                            <option key={k} value={k}>
                              {KIND[k]}
                            </option>
                          ),
                        )}
                      </select>
                    </label>
                    <label>
                      关系
                      <select
                        value={relation}
                        onChange={(e) => filterBy({ relation: e.target.value })}
                      >
                        <option value="">全部关系</option>
                        {Object.entries(RELATION)
                          .filter(
                            ([k]) =>
                              !["aggregate", "directory_group"].includes(k),
                          )
                          .map(([k, v]) => (
                            <option key={k} value={k}>
                              {v}
                            </option>
                          ))}
                      </select>
                    </label>
                  </div>
                )}
              </div>

              <GraphCanvas
                graph={graph}
                scope={viewKey}
                view={context.transform}
                edge={context.edgeId}
                node={context.nodeId}
                observed={known}
                candidate={candidate}
                onView={(transform) => change({ transform }, true)}
                onNode={selectNode}
                onEdge={selectEdge}
                onExplore={(id) =>
                  id === entityId
                    ? change({ depth: depth === 1 ? 2 : 1 }, true)
                    : explore(id)
                }
              >
                <div className="kg-legend">
                  {[...new Set(graph.nodes.map((n) => n.kind))].map((k) => (
                    <span key={k}>
                      <i data-kind={k} />
                      {KIND[k]}
                    </span>
                  ))}
                  <span>大小 = 关联条数</span>
                  {displayGroup && <span>分组可重叠 · 点击展开成员</span>}
                  {candidate && byId[candidate] && (
                    <span>
                      <i className="atlas-dot candidate" />
                      图像候选
                    </span>
                  )}
                  {caseId &&
                    Object.entries(STATUS).filter(([k]) => visibleStatuses.has(k)).map(([k, v]) => (
                      <span key={k}>
                        <i className={"atlas-dot " + k} />
                        {v}
                      </span>
                    ))}
                </div>
              </GraphCanvas>
            </div>
            <aside className={`kg-associations ${showKnowledge ? "is-reading" : ""}`} ref={knowledgePanel}>
              {profileNode && !displayGroup && <nav className="kg-inspector-tabs" aria-label="图谱详情">
                <button aria-pressed={!showKnowledge} onClick={() => setReading(false)}>关系</button>
                <button aria-pressed={showKnowledge} onClick={() => setReading(true)}>条目资料</button>
              </nav>}
              {showKnowledge && <GraphNodeKnowledge key={graph.version + ":" + profileNode.id} entity={profileNode}
                version={graph.version} token={token}
                onExplore={profileNode.id !== graph.center?.id ? () => explore(profileNode.id) : undefined}/>}
              <div className="kg-row-heading">
                <h4>
                  {displayGroup
                    ? "目录分组"
                    : graph.mode === "members"
                      ? "分组成员"
                      : "关联条目"}
                </h4>
                <span>
                  {displayGroup
                    ? graph.groups.length
                    : graph.mode === "members"
                      ? graph.total
                      : graph.edges.length}{" "}
                  条
                </span>
              </div>
              <div className="kg-table-scroll" ref={table}>
                <table>
                  <thead>
                    <tr>
                      <th>{displayGroup ? "分组名称" : "名称与编号"}</th>
                      <th>
                        {displayGroup ? "病种数" : local ? "关系" : "类型"}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {displayGroup
                      ? graph.groups.map((g) => (
                          <tr
                            key={g.id}
                            className={
                              edge?.object === g.id || edge?.subject === g.id
                                ? "selected"
                                : ""
                            }
                          >
                            <td>
                              <button onClick={() => explore(g.id)}>
                                {g.name}
                              </button>
                            </td>
                            <td>{g.members}</td>
                          </tr>
                        ))
                      : graph.mode === "members"
                        ? graph.nodes.map((n) => (
                            <tr
                              key={n.id}
                              className={
                                n.id === node?.id ||
                                edge?.subject === n.id ||
                                edge?.object === n.id
                                  ? "selected"
                                  : ""
                              }
                            >
                              <td>
                                <button onClick={() => selectNode(n.id)}>
                                  {n.name}
                                </button>
                                <small>{n.id}</small>
                              </td>
                              <td>
                                {KIND[n.kind]}{" "}
                                <button onClick={() => explore(n.id)}>
                                  展开
                                </button>
                              </td>
                            </tr>
                          ))
                        : graph.edges.map((e) => {
                            const id =
                              e.subject === graph.center.id
                                ? e.object
                                : e.object === graph.center.id
                                  ? e.subject
                                  : e.object;
                            const selected =
                              e.id === edge?.id ||
                              (node &&
                                (e.subject === node.id ||
                                  e.object === node.id));
                            return (
                              <tr
                                key={e.id}
                                data-edge-row={e.id}
                                onClick={() => selectEdge(e.id)}
                                className={selected ? "selected" : ""}
                              >
                                <td>
                                  <button aria-pressed={node?.id === id} onClick={event => {event.stopPropagation(); selectNode(id);}}>
                                    <i data-kind={byId[id]?.kind} />
                                    <strong>{byId[id]?.name || id}</strong>
                                  </button>
                                  {id === candidate && <span className="kg-observed" data-visual-candidate="true">图像候选</span>}
                                  {known[id] && (
                                    <span
                                      className="kg-observed"
                                      data-status={known[id].status}
                                    >
                                      {STATUS[known[id].status]}
                                    </span>
                                  )}
                                  {e.hop === 2 && (
                                    <small>经 {byId[e.subject]?.name}</small>
                                  )}
                                </td>
                                <td>
                                  <button aria-pressed={e.id === edge?.id}>
                                    {RELATION[e.relation] || e.relation}
                                  </button>
                                </td>
                              </tr>
                            );
                          })}
                  </tbody>
                </table>
              </div>
              {local && (
                <div className="atlas-batches">
                  {graph.buckets
                    .filter((b) => b.total > b.shown || batches[b.relation] > 0)
                    .map((b) => (
                      <React.Fragment key={b.relation}>
                        <button
                          disabled={b.total <= b.shown}
                          onClick={() =>
                            change(
                              {
                                batches: {
                                  ...batches,
                                  [b.relation]: (batches[b.relation] || 0) + 1,
                                },
                              },
                              true,
                            )
                          }
                        >
                          {RELATION[b.relation] || b.relation} ·{" "}
                          {b.total > b.shown
                            ? "展开 +" +
                              Math.min(6, b.total - b.shown) +
                              " / 剩余 " +
                              (b.total - b.shown)
                            : b.start
                              ? "第 " + (b.start + 1) + "–" + b.shown + " 条"
                              : "已显示 " + b.shown}
                        </button>
                        {batches[b.relation] > 0 && (
                          <button
                            onClick={() =>
                              change(
                                {
                                  batches: {
                                    ...batches,
                                    [b.relation]: Math.max(
                                      0,
                                      batches[b.relation] - 1,
                                    ),
                                  },
                                },
                                true,
                              )
                            }
                            aria-label={
                              "收起一批" + (RELATION[b.relation] || b.relation)
                            }
                          >
                            收起一批
                          </button>
                        )}
                      </React.Fragment>
                    ))}
                </div>
              )}
              {graph.mode === "members" &&
                (offset > 0 || graph.next_offset != null) && (
                  <div className="kg-pagination">
                    <button
                      disabled={!offset}
                      onClick={() =>
                        filterBy({ offset: Math.max(0, offset - 32) })
                      }
                    >
                      上一页
                    </button>
                    <button
                      disabled={graph.next_offset == null}
                      onClick={() => filterBy({ offset: graph.next_offset })}
                    >
                      下一页
                    </button>
                  </div>
                )}
            </aside>
          </div>
          {(source || edge) && (
            <section className="clinical-evidence" aria-label="所选条目及来源">
              {edge && (
                <div className="kg-selection">
                  {edge && (
                    <div className="kg-direction">
                      <button onClick={() => explore(edge.subject)}>
                        {byId[edge.subject]?.name}
                      </button>
                      <span className="kg-relation">
                        → {RELATION[edge.relation] || edge.relation} →
                      </span>
                      <button onClick={() => explore(edge.object)}>
                        {byId[edge.object]?.name}
                      </button>
                      {edge.count != null && <span>{edge.count} 个病种</span>}
                    </div>
                  )}
                  {local && edge && (
                    <button
                      onClick={() =>
                        explore(
                          edge.subject === graph.center.id
                            ? edge.object
                            : edge.subject,
                        )
                      }
                    >
                      以此条目为中心
                      <ArrowUpRight size={13} />
                    </button>
                  )}
                  {edge?.metadata?.frequency && (
                    <span>{edge.metadata.frequency}</span>
                  )}
                </div>
              )}
              {sourceError && <p role="alert">{sourceError}</p>}
              {source?.id === sourceId && source && (
                <EvidenceSource source={source} />
              )}
            </section>
          )}
        </section>
      )}
      {(caseId ||
        context.packageId ||
        feature ||
        (local && graph?.center?.kind === "disease")) && (
        <GraphCasePanel
          token={token}
          context={context}
          evidenceById={Object.fromEntries(
            (graph?.edges || [])
              .filter(
                (e) => e.relation === "has_phenotype" && e.subject === entityId,
              )
              .map((e) => [e.object, e.evidence_id]),
          )}
          attachCase={(id) => change({ caseId: id, jobId: "" })}
          openEntity={explore}
          onObservationState={setObservations}
          onCaseWrite={onCaseWrite}
          selectedFeature={
            feature
              ? {
                  hpo_id: feature.id,
                  label: feature.name,
                  evidence_id: related?.evidence_id,
                }
              : null
          }
        />
      )}
      <GraphRagPanel
        token={token}
        center={local && graph?.center?.id === entityId ? graph.center : null}
        caseId={context.caseId}
        caseRequest={context.caseRequest}
        photoMaterialId={context.photoMaterialId}
        openEntity={explore}
      />
    </div>
  );
}
