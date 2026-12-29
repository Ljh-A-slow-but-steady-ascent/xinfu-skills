import React, { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ChevronRight, MessageSquare, Plus, Search, Trash2 } from "lucide-react";
import { Button, Skeleton, TextInput } from "@mantine/core";
import { request } from "./api";
import ClinicalDesign from "./ClinicalDesign";
import "./encounter.css";
import "./clinical-queue.css";

const CaseAssistant = lazy(() => import("./CaseAssistant"));

const recordDate = new Intl.DateTimeFormat("zh-CN", {month:"short", day:"numeric", hour:"2-digit", minute:"2-digit"});

function formatRecordDate(value) {
  if (!value) return "";
  const date = new Date(/[Z+-]\d*:?\d*$/.test(value.slice(10)) ? value : value + "Z");
  return Number.isNaN(date.getTime()) ? "" : recordDate.format(date);
}

function DeleteVisitDialog({item, token, onClose, onDeleted}) {
  const modal = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const dialog = modal.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  async function remove(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError("");
    try {
      await request("/v1/cases/" + encodeURIComponent(item.case_id), {
        method:"DELETE", body:JSON.stringify({confirm_case_id:item.case_id}),
      }, token);
      onDeleted(item.case_id);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  return <dialog ref={modal} className="workbench-delete-dialog" aria-labelledby="delete-visit-title"
    onCancel={event => {event.preventDefault(); if (!busy) onClose();}}>
    <form onSubmit={remove}>
      <h2 id="delete-visit-title">删除就诊</h2>
      <div className="delete-visit-context"><strong>{item.patient_name || item.case_id}</strong><small>{item.case_id}</small></div>
      <p>本次就诊的附件和病例对话也会被删除。</p>
      {error && <p role="alert" className="enc-error">{error}</p>}
      <div className="enc-actions">
        <button type="button" onClick={onClose} disabled={busy}>取消</button>
        <button type="submit" className="workbench-delete-confirm" disabled={busy}>{busy ? "正在删除…" : "删除本次就诊"}</button>
      </div>
    </form>
  </dialog>;
}

export default function ClinicalHome({ token, onOpen, initialAssistant }) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [cases, setCases] = useState(null);
  const [selectedForDeletion, setSelectedForDeletion] = useState(null);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [assistant, setAssistant] = useState(initialAssistant ? true : null);
  const assistantTrigger = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    request("/v1/cases?" + new URLSearchParams({query}), {signal:controller.signal}, token).then(setCases)
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [token, query, revision]);

  function visitDeleted(caseId) {
    setCases(current => current?.filter(item => item.case_id !== caseId) ?? current);
    setSelectedForDeletion(null);
    setRevision(current => current + 1);
  }

  function closeAssistant() {
    setAssistant(false);
    assistantTrigger.current?.focus({preventScroll:true});
  }
  return <ClinicalDesign><div className="clinical-home workbench-home clinical-queue">
    <header className="clinical-hero workbench-hero">
      <h1>临床工作台</h1>
      <div className="enc-actions workbench-actions">
        <Button type="button" leftSection={<Plus size={18}/>} onClick={() => onOpen({type:"newCase"})}>新建门诊就诊</Button>
        <Button type="button" variant="default" leftSection={<MessageSquare size={17}/>} ref={assistantTrigger} aria-expanded={Boolean(assistant)}
          onClick={() => assistant ? closeAssistant() : setAssistant(true)}>病例助手</Button>
      </div>
    </header>
    {error && <p className="enc-error" role="alert">{error}</p>}
    <div className="workbench-layout">
      <section className="workbench-queue" aria-label="就诊记录" aria-busy={cases == null && !error}>
        <div className="workbench-toolbar">
          <h2>就诊记录</h2>
          <form className="clinical-search workbench-search" onSubmit={event => {event.preventDefault(); setQuery(input.trim());}}>
            <TextInput aria-label="跨病例搜索" maxLength={120} placeholder="搜索姓名、门诊号、病例号或主诉"
              leftSection={<Search size={16}/>} value={input} onChange={event => setInput(event.target.value)}/>
            <Button variant="default" type="submit">搜索</Button>
            {query && <Button variant="subtle" type="button" onClick={() => {setInput(""); setQuery("");}}>清除</Button>}
          </form>
        </div>
        {cases == null && !error && <div className="workbench-empty" role="status">
          <span>正在读取记录…</span><Skeleton h={12} w="68%" animate={false} /><Skeleton h={12} w="48%" animate={false} />
        </div>}
        {cases?.length > 0 && <>
          <div className="workbench-columns" aria-hidden="true"><span>患者</span><span>主诉</span><span>最近更新</span></div>
          <ul className="clinical-rows workbench-rows">{cases.map(item => <li key={item.case_id}>
            <button type="button" className="workbench-record" onClick={() => onOpen({type:"case", id:item.case_id})}>
              <span className="workbench-row-copy"><strong>{item.patient_name || item.case_id}</strong>
                {item.outpatient_no && <small>{item.outpatient_no}</small>}
              </span>
              <span className="workbench-row-complaint">{item.chief_complaint || item.case_id}</span>
              <span className="workbench-row-meta">
                <time className="workbench-row-date" dateTime={item.updated_at || item.created_at}>{formatRecordDate(item.updated_at || item.created_at)}</time>
              </span>
              <ChevronRight className="workbench-row-arrow" size={17} aria-hidden="true"/>
            </button>
            <button type="button" className="workbench-delete"
              title="删除就诊" aria-label={`删除就诊：${item.patient_name || item.case_id}`}
              onClick={() => setSelectedForDeletion(item)}><Trash2 size={17}/></button>
          </li>)}</ul>
        </>}
        {cases?.length === 0 && <p className="workbench-empty">无匹配就诊</p>}
      </section>
    </div>
    {selectedForDeletion && <DeleteVisitDialog key={selectedForDeletion.case_id} item={selectedForDeletion} token={token}
      onClose={() => setSelectedForDeletion(null)} onDeleted={visitDeleted}/>}
    {assistant !== null && <Suspense fallback={null}>
      <CaseAssistant open={assistant} onClose={closeAssistant} token={token} onChooseCase={id => onOpen({type:"case",id,assistant:true})}
        onNewCase={() => onOpen({type:"newCase",assistant:true})}/>
    </Suspense>}
  </div></ClinicalDesign>;
}
