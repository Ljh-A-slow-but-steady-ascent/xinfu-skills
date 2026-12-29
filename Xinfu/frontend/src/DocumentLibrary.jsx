import { useEffect, useRef, useState } from "react";
import { Archive, Check, FilePenLine, LoaderCircle, Plus, Search, Trash2, X } from "lucide-react";
import { request } from "./api";

const documentsPath = "/v1/agent/documents";
const foldersPath = "/v1/workspace/folders";
const dateFormat = new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short" });

export default function DocumentLibrary({ token, onOpen }) {
  const [items, setItems] = useState(null);
  const [query, setQuery] = useState("");
  const [folders, setFolders] = useState([]);
  const [folder, setFolder] = useState("");
  const [revision, setRevision] = useState(0);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const uploadRef = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    request(foldersPath, { signal: controller.signal }, token)
      .then(setFolders)
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [token, revision]);

  useEffect(() => {
    const controller = new AbortController();
    const path = folder ? documentsPath + "?" + new URLSearchParams({ folder_id: folder }) : documentsPath;
    request(path, { signal: controller.signal }, token)
      .then(setItems)
      .catch(err => {
        if (controller.signal.aborted) return;
        setItems([]);
        setError(err.message);
      });
    return () => controller.abort();
  }, [token, folder, revision]);

  const needle = query.trim().toLowerCase();
  const filtered = (items || []).filter(item => JSON.stringify(item).toLowerCase().includes(needle));
  const folderNames = Object.fromEntries(folders.map(item => [item.folder_id, item.name]));

  async function save(path, options, message, afterSave) {
    setError("");
    setNotice("");
    try {
      const saved = await request(path, options, token);
      afterSave?.(saved);
      setNotice(message);
      setRevision(previous => previous + 1);
    } catch (err) {
      setError(err.message);
    }
  }

  function createFolder() {
    const name = window.prompt("文件夹名称")?.trim();
    if (!name) return;
    void save(foldersPath, { method: "POST", body: JSON.stringify({ name, parent_id: null }) }, "已创建文件夹");
  }

  function deleteFolder(item) {
    if (!window.confirm(`删除文件夹“${item.name}”？其中的内容将移回根目录。`)) return;
    void save(`${foldersPath}/${item.folder_id}`, { method: "DELETE" }, "已删除文件夹", () => {
      setFolder(current => current === item.folder_id ? "" : current);
    });
  }

  function move(item, folderId) {
    const location = folderNames[folderId];
    void save("/v1/workspace/items", {
      method: "PUT",
      body: JSON.stringify({ resource_type: "document", resource_id: item.document_id, folder_id: folderId || null }),
    }, location ? `已移入文件夹“${location}”` : "已移回根目录");
  }

  function upload(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    const body = new FormData();
    body.set("file", file);
    if (folder) body.set("folder_id", folder);
    event.target.value = "";
    void save(documentsPath + "/upload", { method: "POST", body }, "已上传文档");
  }

  function remove(item, event) {
    event.stopPropagation();
    if (!window.confirm(`确定删除“${item.title || item.filename}”？此操作不可撤销。`)) return;
    void save(`${documentsPath}/${item.document_id}`, { method: "DELETE" }, "删除完成");
  }

  return <div className="library-layout">
    <aside className="folder-panel">
      <span className="folder-heading">目录</span>
      <button className={folder ? "" : "active"} onClick={() => setFolder("")}><Archive size={15} />全部内容</button>
      {folders.map(item => <div className={`folder-entry ${folder === item.folder_id ? "active" : ""}`} key={item.folder_id}>
        <button onClick={() => setFolder(item.folder_id)}><Archive size={13} />{item.name}</button>
        <button aria-label={`删除文件夹 ${item.name}`} onClick={() => deleteFolder(item)}><X size={12} /></button>
      </div>)}
      <button className="new-folder" onClick={createFolder}><Plus size={14} />新建文件夹</button>
    </aside>
    <div className="library">
      <div className="library-overview"><h1>文档库</h1></div>
      {notice && <div className="library-notice" role="status"><Check size={14} />{notice}</div>}
      {error && <div className="form-error" role="alert">{error}</div>}
      <div className="library-toolbar">
        <div className="library-search"><Search size={16} /><input placeholder="搜索文档" value={query} onChange={e => setQuery(e.target.value)} /></div>
        <input hidden ref={uploadRef} type="file" accept=".md,.txt,.json,.csv" onChange={upload} />
        <button className="upload-document" onClick={() => uploadRef.current?.click()}><Plus size={15} />上传文档</button>
      </div>
      {items === null ? <div className="drawer-state"><LoaderCircle className="spin" />正在读取…</div> :
        <div className="library-list">
          {!filtered.length && <div className="library-empty"><Archive /><strong>{needle ? "没有找到相关内容" : "这里还没有记录"}</strong></div>}
          {filtered.map(item => {
            const id = item.document_id;
            const open = () => onOpen({ type: "document", id, data: item });
            const date = new Date(item.updated_at || item.created_at);
            return <div className="library-row" key={id} onClick={open}>
              <span className="library-icon"><FilePenLine /></span>
              <span>
                <strong>{item.title || item.filename || id}</strong>
                <small>{item.filename} · 第 {item.revision} 版<b className="folder-badge">{folderNames[item.folder_id] || "未归档"}</b></small>
              </span>
              <select aria-label={`移动 ${item.title || item.filename}`} value={item.folder_id || ""}
                onClick={event => event.stopPropagation()} onChange={event => move(item, event.target.value)}>
                <option value="">未归档</option>
                {folders.map(entry => <option value={entry.folder_id} key={entry.folder_id}>{entry.name}</option>)}
              </select>
              <em>{Number.isNaN(date.getTime()) ? "" : dateFormat.format(date)}</em>
              <button className="row-delete" aria-label={`删除 ${item.title || item.filename}`} onClick={event => remove(item, event)}><Trash2 size={14} /></button>
            </div>;
          })}
        </div>}
    </div>
  </div>;
}
