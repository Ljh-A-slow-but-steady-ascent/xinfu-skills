import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronLeft, ChevronRight, Download, LoaderCircle, Maximize2, Search, Upload, X } from "lucide-react";
import { fetchBlob, request } from "./api";
import { browserStorage } from "./storage";
import { LocalImage, UploadFileField, uploadMaterial } from "./MaterialUpload";
import "./publications.css";

const API = "/v1/knowledge/publications";
const TYPES = {image:"图版", table:"表格", text:"正文"};
const STAGES = {queued:"等待解析", parsing:"正在解析文献", indexing:"正在发布文献", published:"发布完成", failed:"发布失败"};

function PublishForm({token, onComplete}) {
  const [open,setOpen]=useState(false), [job,setJob]=useState(()=>{ const id=browserStorage.getItem("xinfu_pdf_publish_job"); return id?{id,stage:"queued"}:null; }), [err,setErr]=useState(""), [busy,setBusy]=useState(false);
  const formRef=useRef(null);
  useEffect(()=>{
    if(!job?.id || ["failed","published"].includes(job.stage)) return;
    let live=true, timer;
    async function poll(){
      try {
        const next=await request(API+"/jobs/"+job.id,{},token);
        if(!live) return;
        setJob(next);
        if(["published","failed"].includes(next.stage))browserStorage.removeItem("xinfu_pdf_publish_job");
        if(next.stage==="published"){formRef.current?.reset();setOpen(false);onComplete(next.publication);}
        if(next.stage==="failed")setErr(next.error);
        if(!["failed","published"].includes(next.stage))timer=setTimeout(poll,1200);
      } catch(e){if(live){setErr(e.message);timer=setTimeout(poll,3000);}}
    }
    timer=setTimeout(poll,600);return ()=>{live=false;clearTimeout(timer);};
  },[job?.id,token]);
  async function publish(e){
    e.preventDefault();setErr("");setBusy(true);
    try{const task=await uploadMaterial(API+"/jobs",e.currentTarget,token);browserStorage.setItem("xinfu_pdf_publish_job",task.id);setJob(task);}
    catch(ex){setErr(ex.message);}finally{setBusy(false);}
  }
  const running=busy || (job && !["failed","published"].includes(job.stage));
  return <section className="pub-import"><button className="pub-outline" onClick={()=>setOpen(!open)} aria-expanded={open}><Upload size={15}/>导入公开 PDF</button>
    {open && <form onSubmit={publish} ref={formRef}><h3>发布公开文献</h3>
      <UploadFileField label="本地 PDF" accept=".pdf,application/pdf" />
      {[["title","文献题名"],["author","作者"],["year","出版年份"],["source","出版来源 URL"],["license","出版许可"]].map(([key,label])=><label key={key}>{label}<input required type={key==="source"?"url":"text"} name={key} pattern={key==="year"?"[0-9]{4}":undefined} placeholder={key==="license"?"例如 CC BY 4.0":undefined}/></label>)}
      <button className="pub-primary" disabled={running}>{running?"发布中…":"解析并发布"}</button>
    </form>}
    {job && <p role="status">{STAGES[job.stage]}</p>}{err && <p role="alert">{err}</p>}
  </section>;
}

function PagePreview({page,record,token}) {
  if(!page) return null;
  const [x,y,r,b]=record.bbox;
  return <div className="pub-page-image" style={{aspectRatio:page.width+"/"+page.height}}>
    <LocalImage url={page.preview} token={token} alt={"PDF 原文第 "+page.number+" 页"}/>
    <span className="pub-box" style={{left:100*x/page.width+"%",top:100*y/page.height+"%",width:100*(r-x)/page.width+"%",height:100*(b-y)/page.height+"%"}}/>
  </div>;
}

export default function Publications({token}){
  const [library,setLibrary]=useState(null), [id,setId]=useState(""), [doc,setDoc]=useState(null), [selected,setSelected]=useState("");
  const [query,setQuery]=useState(""), [result,setResult]=useState(null), [working,setWorking]=useState(false), [err,setErr]=useState("");
  const dialog=useRef(null), pending=useRef(null), evidence=useRef(null);
  async function refresh(preferred){
    try{const data=await request(API,{},token);setLibrary(data);setId(preferred || data.items[0]?.id || "");}
    catch(e){setErr(e.message);}
  }
  useEffect(()=>{refresh();return ()=>pending.current?.abort();},[token]);
  useEffect(()=>{
    let live=true;
    pending.current?.abort();setDoc(null);setResult(null);setWorking(false);setErr("");
    if(id)request(API+"/"+id,{},token).then(data=>{
      if(!live)return;
      const images=data.records.filter(r=>r.modality==="image");
      const initial=images.at(-1) || data.records[0];
      const firstQuery=initial?.content?.split(". ").slice(0,2).join(". ").slice(0,300) || "";
      setDoc(data);setSelected(initial?.id);setQuery(firstQuery);
      if(firstQuery && data.indexed)search(firstQuery);
    }).catch(e=>{if(live)setErr(e.message);});
    return ()=>{live=false;};
  },[id,token]);
  const record=doc?.records.find(r=>r.id===selected);
  const group=doc?.records.filter(r=>r.modality===record?.modality) || [];
  const offset=group.findIndex(r=>r.id===selected);
  const page=doc?.pages.find(p=>p.number===record?.pdf_page);
  function chooseType(type){
    const items=doc.records.filter(r=>r.modality===type);
    const first=type==="table"?items.find(r=>/^Table\s+\d/i.test(r.section)):null;
    if(first||items[0])setSelected((first||items[0]).id);
  }
  async function search(value){
    const q=value.trim();if(!q)return;
    pending.current?.abort();const controller=new AbortController();pending.current=controller;
    setWorking(true);setErr("");setResult(null);setQuery(q);
    try{
      const data=await request(API+"/"+id+"/search",{method:"POST",signal:controller.signal,body:JSON.stringify({query:q})},token);
      if(!controller.signal.aborted)setResult({...data,query:q});
    }catch(e){if(!controller.signal.aborted)setErr(e.message);}
    finally{if(!controller.signal.aborted)setWorking(false);}
  }
  async function download(){
    try{
      const blob=await fetchBlob(API+"/"+id+"/original",token), url=URL.createObjectURL(blob);
      const a=document.createElement("a");a.href=url;a.download=doc.title+".pdf";a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
    }catch(e){setErr(e.message);}
  }
  return <div className="pub-workspace">
    <header className="pub-title"><h2>文献解析</h2>{library && <PublishForm token={token} onComplete={refresh}/>}</header>
    {err && <p className="pub-error" role="alert">{err}</p>}
    {library?.items.length>1 && <label className="pub-picker">当前文献<select value={id} onChange={e=>setId(e.target.value)}>{library.items.map(x=><option key={x.id} value={x.id}>{x.title}</option>)}</select></label>}
    {!doc && <p role="status">{library && !library.items.length?"尚未导入公开 PDF":err?"":"正在读取文献…"}</p>}
    {doc && record && <>
      <article className="pub-paper"><div className="pub-paper-meta"><span>{doc.year}</span><a href="https://creativecommons.org/licenses/by/4.0/" hidden={doc.license!=="CC BY 4.0"} target="_blank" rel="noreferrer">{doc.license}</a>{doc.license!=="CC BY 4.0" && <span>{doc.license}</span>}</div>
        <h3 lang="en">{doc.title}</h3><div className="pub-byline"><span>{doc.author}</span><a href={doc.source} target="_blank" rel="noreferrer">出版来源 ↗</a><button onClick={download}><Download size={14}/>下载原文 PDF</button></div>
      </article>
      <div className="pub-evidence-grid" ref={evidence}><article className="pub-evidence">
        <header><h3>解析内容</h3><div className="pub-type" aria-label="内容类型">{Object.entries(TYPES).map(([key,label])=><button aria-pressed={record.modality===key} key={key} disabled={!doc.counts[key]} onClick={()=>chooseType(key)}>{label}</button>)}</div></header>
        <div className="pub-item-head"><strong>{record.section}</strong><span>第 {record.pdf_page} 页</span><div><button aria-label="上一片段" disabled={offset===0} onClick={()=>setSelected(group[offset-1].id)}><ChevronLeft size={15}/></button><span>{offset+1} / {group.length}</span><button aria-label="下一片段" disabled={offset===group.length-1} onClick={()=>setSelected(group[offset+1].id)}><ChevronRight size={15}/></button></div></div>
        {record.asset_url && <div className="pub-figure"><LocalImage url={record.asset_url} token={token} alt={record.section+" 文献图版"}/></div>}
        {record.table_rows && <div className="pub-table" tabIndex={0} aria-label="论文解析表格"><table><thead><tr>{record.table_rows[0].map((v,i)=><th key={i}>{v}</th>)}</tr></thead><tbody>{record.table_rows.slice(1).map((r,i)=><tr key={i}>{r.map((v,j)=><td key={j}>{v}</td>)}</tr>)}</tbody></table></div>}
        <p lang="en" className="pub-caption">{record.table_rows?record.content.split("\n")[0]:record.content}</p>
        {record.visual_description && <details className="pub-caption"><summary>图版解读</summary><p lang="en">{record.visual_description}</p></details>}
        <button className="pub-outline" disabled={working || !doc.indexed} onClick={()=>search(record.content.split("\n")[0].slice(0,220))}><Search size={15}/>用此片段检索</button>
      </article><aside className="pub-source"><header><h3>原页定位</h3><button className="pub-outline" onClick={()=>dialog.current.showModal()}><Maximize2 size={14}/>放大</button></header><PagePreview page={page} record={record} token={token}/></aside></div>
      <dialog className="pub-dialog" ref={dialog} onClick={e=>{if(e.target===dialog.current)dialog.current.close();}}><header><strong>原文第 {record.pdf_page} 页</strong><button onClick={()=>dialog.current.close()} aria-label="关闭原页"><X size={18}/></button></header>{page && <PagePreview page={page} record={record} token={token}/>}</dialog>
      <section className="pub-search"><header><h3><Search size={18}/>证据检索</h3></header>
        <form onSubmit={e=>{e.preventDefault();search(query);}}><input aria-label="文献检索问题" value={query} maxLength={500} onChange={e=>setQuery(e.target.value)} placeholder="输入图注、表名或研究问题"/><button className="pub-primary" disabled={working || !query.trim() || !doc.indexed}>{working?<LoaderCircle size={15} className="spin"/>:<Search size={15}/>}检索</button></form>
        {result && <div aria-live="polite">{!result.hits.length && <p className="pub-result-status">本文无匹配结果</p>}
          <div className="pub-hits">{result.hits.map(hit=>{const r=doc.records.find(x=>x.id===hit.id);return r && <button key={hit.id} onClick={()=>{setSelected(hit.id);evidence.current?.scrollIntoView({block:"start"});}}><span><strong>{TYPES[r.modality]} · {r.section}</strong><small>{r.content.slice(0,150)}</small></span><i>第 {r.pdf_page} 页</i></button>;})}</div>
        </div>}
      </section>
      <details className="pub-trace"><summary><Check size={16}/>处理记录</summary><dl><dt>解析完成</dt><dd>{new Date(doc.parsed_at).toLocaleString("zh-CN")}</dd></dl></details>
    </>}
  </div>;
}
