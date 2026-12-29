import React, { useEffect, useRef, useState } from "react";
import {
  Accordion, ActionIcon, Alert, Button, Group, Loader, Menu, Modal, Paper, Popover, ScrollArea,
  Select, Stack, Tabs, TextInput, Textarea, ThemeIcon, Timeline, UnstyledButton,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  ArrowDown, ArrowLeftRight, ArrowUp, ArrowUpRight, BookOpen, Check, ChevronDown, ChevronRight, ClipboardList,
  ExternalLink, FileText, History, Layers3, MessageCircle, Pencil, Plus, RotateCcw, Search, Stethoscope, Trash2, X,
} from "lucide-react";
import { useStickToBottom } from "use-stick-to-bottom";
import { followAgentRun, request } from "./api";
import { createReplyPacer } from "./replyPacing";
import { browserStorage } from "./storage";
import CaseAssistantWindow from "./CaseAssistantWindow";
import ClinicalDesign from "./ClinicalDesign";

const PublicMarkdown = React.lazy(() => import("react-markdown"));
const CASE_STARTERS = [
  {label:"概览病例", query:"梳理本次就诊的关键线索", icon:ClipboardList},
  {label:"回顾病史", query:"查看本次就诊的主诉和现病史", icon:BookOpen},
  {label:"查皮损测量", query:"上次和本次的皮损测量有什么变化？", icon:ArrowLeftRight},
];
const GENERAL_STARTERS = [
  {label:"解释一个概念", query:"飞机为什么能飞起来？", icon:BookOpen},
  {label:"学习编程", query:"用一个小例子带我入门 C++。", icon:MessageCircle},
];
const DEFAULT_CONVERSATION = "default";
const threadDate = new Intl.DateTimeFormat("zh-CN", {month:"short", day:"numeric", hour:"2-digit", minute:"2-digit"});
const DSH_MODEL_IDS = new Set(["dsh-default", "dsh-reasoning"]);
const MODEL_LABELS = {"deepseek-flash":"DeepSeek Flash", "deepseek-v4-pro":"DeepSeek V4 Pro"};
const EDIT_STATUS = {
  applied: "已写入本次就诊",
  dismissed: "已放弃变更",
  stale: "病例已更新，请重新提出修改。",
};

function CaseChoices({ token, onPick, onNewCase }) {
  const [input, setInput] = useState("");
  const [query] = useDebouncedValue(input.trim(), 220);
  const [cases, setCases] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    request("/v1/cases?" + new URLSearchParams({query}), {signal:controller.signal}, token)
      .then(result => { if (!controller.signal.aborted) setCases(result); })
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [token, query]);

  return <Stack gap={10} className="assistant-case-choices">
    <TextInput data-autofocus autoComplete="off" aria-label="搜索病例" placeholder="姓名、门诊号或主诉"
      leftSection={<Search size={16}/>} maxLength={120} value={input} onChange={event => setInput(event.target.value)}/>
    {error ? <Alert color="red" role="alert">{error}</Alert> : cases === null ? <div role="status" className="assistant-picker-state"><Loader size="xs"/>读取就诊…</div> :
      cases.length ? <ScrollArea.Autosize mah={236} scrollbarSize={5}>
        <ul className="assistant-picker-rows">{cases.map(item => <li key={item.case_id}>
          <UnstyledButton className="assistant-picker-row" onClick={() => onPick(item.case_id)}>
            <ThemeIcon variant="light" color="xinfu" size={32}><FileText size={16}/></ThemeIcon>
            <span><strong>{item.patient_name || item.case_id}</strong><small>{item.outpatient_no || item.case_id}</small></span>
            <ChevronRight size={15} aria-hidden="true"/>
          </UnstyledButton>
        </li>)}</ul>
      </ScrollArea.Autosize> : <p className="assistant-picker-state">无匹配就诊</p>}
    <Button variant="light" leftSection={<Plus size={16}/>} onClick={onNewCase}>导入或新建病例</Button>
  </Stack>;
}

export function CaseAssistantPicker({ token, onOpen }) {
  return <ClinicalDesign><div className="clinical-home">
    <header className="clinical-hero"><h1>选择病例</h1></header>
    <Paper withBorder p="lg" className="assistant-picker-page">
      <CaseChoices token={token} onPick={id => onOpen({type:"case", id, assistant:true})}
        onNewCase={() => onOpen({type:"newCase", assistant:true})}/>
    </Paper>
  </div></ClinicalDesign>;
}

export default function CaseAssistantOverlay({ open, onClose, ...props }) {
  return <ClinicalDesign>
    <CaseAssistantWindow open={open} onClose={onClose}><CaseAssistant {...props}/></CaseAssistantWindow>
  </ClinicalDesign>;
}

export function EncounterAssistant({hidden, onClose, onPopOut, ...props}) {
  const [working, setWorking] = useState(false);
  return <section id="encounter-assistant" className="encounter-assistant-dock" aria-label="病例助手" hidden={hidden}>
    <header>
      <MessageCircle size={16} aria-hidden="true"/><strong>病例助手</strong>
      <ActionIcon variant="subtle" aria-label="弹出病例助手" title="弹出病例助手" disabled={working} onClick={onPopOut}><ExternalLink size={15}/></ActionIcon>
      <ActionIcon variant="subtle" aria-label="收起病例助手" title="收起病例助手" onClick={onClose}><X size={17}/></ActionIcon>
    </header>
    <CaseAssistant {...props} embedded onBusy={setWorking}/>
  </section>;
}

function SourceList({ sources, onSource }) {
  sources = sources?.filter(source => !source.report_id);
  if (!sources?.length) return null;
  return <Accordion variant="contained" className="case-assistant-sources" chevronSize={15}>
    <Accordion.Item value="sources">
      <Accordion.Control icon={<Layers3 size={15}/>}>{sources.length} 条来源</Accordion.Control>
      <Accordion.Panel><ul>
        {sources.map((source, index) => <li key={index}>
          <UnstyledButton className="assistant-source-link" onClick={() => onSource(source)}>
            <FileText size={15}/><span><strong>{source.label}</strong><small>{source.text}</small></span><ArrowUpRight size={15}/>
          </UnstyledButton>
        </li>)}
      </ul></Accordion.Panel>
    </Accordion.Item>
  </Accordion>;
}

function ChangeCard({turn, busy, onDecision}) {
  if (!turn.action) return null;
  return <Paper radius={12} withBorder className="case-assistant-diff">
    <h3>病历变更</h3>
    {turn.action.changes.map(change => <div className="case-assistant-field" key={change.label}>
      <strong>{change.label}</strong>
      <dl><div><dt>原值</dt><dd>{change.before || "未记录"}</dd></div>
        <div><dt>修改后</dt><dd>{change.after}</dd></div></dl>
    </div>)}
    {turn.action.status === "pending" ? <Group gap={8}>
      <Button size="compact-sm" disabled={Boolean(busy)} onClick={() => onDecision(turn, true)}>确认写入</Button>
      <Button size="compact-sm" variant="subtle" disabled={Boolean(busy)} onClick={() => onDecision(turn, false)}>放弃</Button>
    </Group> : <p className="assistant-meta" role="status">{EDIT_STATUS[turn.action.status]}</p>}
  </Paper>;
}

function Reply({turn, busy, onDecision, onSource, onDocument}) {
  const label = turn.model ? MODEL_LABELS[turn.model] || turn.model
    : turn.action ? "变更预览" : "病例助手";
  return <div className="case-assistant-reply">
    <ThemeIcon color="xinfu" variant="light" radius="xl" size={30}>
      {turn.model ? <MessageCircle size={16}/> : <Stethoscope size={16}/>}
    </ThemeIcon>
    <div className="case-assistant-answer">
      <div className="case-assistant-reply-label">{label}</div>
      {turn.model ? <div className="case-assistant-public"><React.Suspense fallback={<p>{turn.answer}</p>}>
        <PublicMarkdown skipHtml disallowedElements={["img"]}>{turn.answer}</PublicMarkdown>
      </React.Suspense></div> : <p className="assistant-case-answer">{turn.answer}</p>}
      {turn.document && onDocument && <Button variant="light" color="xinfu" size="compact-sm"
        leftSection={<FileText size={15}/>} rightSection={<ArrowUpRight size={14}/>}
        onClick={() => onDocument(turn.document)}>打开可编辑报告</Button>}
      <SourceList sources={turn.sources} onSource={onSource}/>
      <ChangeCard turn={turn} busy={busy} onDecision={onDecision}/>
    </div>
  </div>;
}

function CaseAssistant({ token, id, patient, visitNumber, onChooseCase, onNewCase, onSource, onSaved, onDocument, embedded, onBusy }) {
  const [transcript, setTranscript] = useState(null);
  const [threads, setThreads] = useState(null);
  const [scope, setScope] = useState(id ? "case" : "general");
  const [drafts, setDrafts] = useState({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [models, setModels] = useState([]);
  const [caseModel, setCaseModel] = useState(null);
  const [publicModel, setPublicModel] = useState(null);
  const [pendingQuestion, setPendingQuestion] = useState("");
  const [liveReply, setLiveReply] = useState(null);
  const [picker, setPicker] = useState(false);
  const [dialog, setDialog] = useState(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [dialogError, setDialogError] = useState("");
  const {scrollRef, contentRef, scrollToBottom, isAtBottom} = useStickToBottom({initial:"instant", resize:"instant"});
  const activeRequest = useRef(null);
  const casePath = id ? "/v1/encounters/" + encodeURIComponent(id) + "/assistant" : "";
  const general = scope === "general";
  const assistantPath = general ? "/v1/assistant/general" : casePath;
  const listPath = assistantPath + "/conversations";
  const selectionKey = "xinfu_threads_v2_assistant_" + (general ? "general" : id);
  const currentThread = threads?.path === listPath ? threads : null;
  const conversationId = currentThread?.selected;
  const conversationTitle = currentThread?.items.find(item => item.id === conversationId)?.title || "对话";
  const sessionKey = conversationId ? assistantPath + "/" + conversationId : null;
  const messages = sessionKey ? (transcript?.key === sessionKey ? transcript.turns : null) : (currentThread ? [] : null);
  const ready = messages !== null;
  const input = drafts[sessionKey] || "";
  const availableModels = models;
  const recentModel = messages?.findLast(item => item.model)?.model;
  const savedModel = availableModels.find(item => item.label === (MODEL_LABELS[recentModel] || recentModel));
  const selectedModel = availableModels.find(item => item.id === (general ? publicModel : caseModel));
  const effectiveModel = selectedModel?.id || savedModel?.id || availableModels[0]?.id;

  useEffect(() => { onBusy?.(Boolean(busy)); }, [busy, onBusy]);
  useEffect(() => () => activeRequest.current?.abort(), []);
  useEffect(() => {
    const controller = new AbortController();
    request((casePath || "/v1/assistant") + "/models", {signal:controller.signal}, token)
      .then(data => { if (!controller.signal.aborted) setModels(data.filter(model => DSH_MODEL_IDS.has(model.id))); })
      .catch(() => { if (!controller.signal.aborted) setModels([]); });
    return () => controller.abort();
  }, [casePath, token, attempt]);

  useEffect(() => {
    const controller = new AbortController();
    request(listPath, {signal:controller.signal}, token).then(data => {
      if (controller.signal.aborted) return;
      const saved = browserStorage.getItem(selectionKey);
      const selected = data.items.find(item => item.id === saved)?.id ||
        data.items.find(item => item.id === DEFAULT_CONVERSATION)?.id || data.items[0]?.id || null;
      if (selected) browserStorage.setItem(selectionKey, selected);
      setThreads({path:listPath, items:data.items, selected});
    }).catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [listPath, selectionKey, token, attempt]);

  useEffect(() => {
    if (!conversationId) return;
    const controller = new AbortController();
    async function restore() {
      try {
        const query = "?" + new URLSearchParams({conversation_id:conversationId});
        const data = await request(assistantPath + (general ? "/history" : "") + query, {signal:controller.signal}, token);
        if (controller.signal.aborted || activeRequest.current) return;
        setTranscript({key:sessionKey, turns:data.filter(turn => turn.status !== "RUNNING")});
        const running = data.findLast(turn => turn.status === "RUNNING");
        if (running) {
          activeRequest.current = controller;
          setPendingQuestion(running.question);
          setBusy("ask");
          await receiveRun(running.id, running.model, running.question, controller.signal);
        }
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message);
      } finally {
        if (activeRequest.current === controller) {
          activeRequest.current = null;
          if (controller.signal.aborted) return;
          setBusy("");
          setPendingQuestion("");
          setLiveReply(null);
        }
      }
    }
    void restore();
    return () => controller.abort();
  }, [assistantPath, conversationId, sessionKey, general, token, attempt]);

  useEffect(() => {
    void scrollToBottom("instant");
  }, [sessionKey, ready, scrollToBottom]);
  useEffect(() => {
    if (pendingQuestion) void scrollToBottom("instant");
  }, [pendingQuestion, scrollToBottom]);

  function setDraft(text) {
    setDrafts(current => ({...current,[sessionKey]:text}));
  }

  function openDialog(type, turn = null) {
    setDraftTitle(conversationTitle);
    setDialogError("");
    setDialog({type, turn});
  }

  async function manageThread(event) {
    event.preventDefault();
    if (!dialog || busy || !conversationId) return;
    const {type, turn} = dialog;
    const restore = type === "restore", rename = type === "rename";
    const endpoint = "/v1/assistant/conversations/" + encodeURIComponent(conversationId) +
      (restore ? "/restore" : "") + (general ? "" : "?" + new URLSearchParams({case_id:id}));
    const method = restore ? "POST" : rename ? "PATCH" : "DELETE";
    const body = restore ? JSON.stringify({turn_id:turn.id}) : rename ? JSON.stringify({title:draftTitle.trim()}) : undefined;
    setBusy("manage"); setDialogError(""); setError("");
    try {
      const updated = await request(endpoint, {method, body}, token);
      let items, selected;
      if (restore) {
        items = [updated, ...currentThread.items];
        selected = updated.id;
      } else if (rename) {
        items = currentThread.items.map(item => item.id === conversationId ? updated : item);
        selected = conversationId;
      } else {
        items = currentThread.items.filter(item => item.id !== conversationId);
        selected = items[0]?.id ?? null;
        setDrafts(current => {
          const next = {...current};
          delete next[sessionKey];
          return next;
        });
      }
      if (selected) browserStorage.setItem(selectionKey, selected);
      else browserStorage.removeItem(selectionKey);
      setThreads({path:listPath, items, selected});
      setDialog(null);
    } catch (err) { setDialogError(err.message); }
    finally { setBusy(""); }
  }

  function selectThread(next) {
    browserStorage.setItem(selectionKey, next);
    setThreads(current => ({...current, selected:next}));
    setError("");
  }

  async function createThread() {
    if (!currentThread || activeRequest.current || busy) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    setBusy("new");
    setError("");
    try {
      const created = await request(listPath, {method:"POST", signal:controller.signal}, token);
      if (controller.signal.aborted) return;
      browserStorage.setItem(selectionKey, created.id);
      setThreads(current => ({...current, selected:created.id, items:[created, ...current.items]}));
    } catch (err) {
      if (!controller.signal.aborted) setError(err.message);
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null;
      if (!controller.signal.aborted) setBusy("");
    }
  }

  function addTurn(turn) {
    setTranscript(current => current?.key === sessionKey ? {
      ...current, turns:[...current.turns.filter(item => item.id !== turn.id), turn],
    } : current);
  }

  async function receiveRun(runId, model, question, signal) {
    setLiveReply({model, answer:""});
    const pace = createReplyPacer(answer => setLiveReply({model, answer}), signal);
    try {
      let completed = await followAgentRun(runId, token, signal, frame => {
        if (frame.status === "RUNNING" && frame.assistant_text) pace.offer(frame.assistant_text);
      });
      const deadline = Date.now() + 95000;
      while (!completed && Date.now() < deadline && !signal.aborted) {
        const frame = await request("/v1/agent/runs/" + runId, {signal}, token);
        if (frame.status !== "RUNNING") completed = frame;
        else {
          if (frame.assistant_text) pace.offer(frame.assistant_text);
          await new Promise(resolve => setTimeout(resolve, 750));
        }
      }
      if (signal.aborted) return;
      if (completed?.status !== "COMPLETED") throw new Error(completed?.message || "回复超时，请重试。");
      const chat = completed.result?.chat;
      const answer = chat?.response || completed.message;
      await pace.finish(answer);
      if (signal.aborted) return;
      addTurn({id:completed.run_id, question, answer, model, sources:chat?.sources || [],
        created_at:completed.created_at || new Date().toISOString()});
    } finally {
      pace.dispose();
    }
  }

  async function send(question, deliverable) {
    if (!question || busy || !conversationId || !ready || (!effectiveModel && !deliverable) || activeRequest.current) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    setBusy("ask"); setError(""); setPendingQuestion(question); setDraft("");
    try {
      const next = await request(assistantPath, {
        method:"POST", signal:controller.signal,
        body:JSON.stringify({message:question, model:effectiveModel, conversation_id:conversationId, deliverable}),
      }, token);
      if (next.general_run_id || next.assistant_run_id) {
        await receiveRun(next.general_run_id || next.assistant_run_id, next.model, question, controller.signal);
      }
      else {
        addTurn(next);
        if (next.document) void onSaved?.().catch(() => {});
      }
      const updated = await request(listPath, {signal:controller.signal}, token).catch(() => null);
      if (updated && !controller.signal.aborted) setThreads(current => ({...current, items:updated.items}));
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(err.message);
        setDrafts(current => ({...current,[sessionKey]:current[sessionKey] || question}));
      }
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null;
      if (!controller.signal.aborted) {
        setBusy(""); setPendingQuestion(""); setLiveReply(null);
      }
    }
  }

  async function decide(turn, confirm) {
    if (busy) return;
    setBusy(turn.id); setError("");
    try {
      const next = await request(casePath + "/" + encodeURIComponent(turn.id) + "/decision",
        {method:"POST", body:JSON.stringify({confirm, conversation_id:conversationId})}, token);
      setTranscript(current => current?.key === sessionKey ? {
        ...current, turns:current.turns.map(item => item.id === next.id ? next : item),
      } : current);
      if (next.action.status === "applied") await onSaved?.();
    } catch (err) { setError(err.message); }
    finally { setBusy(""); }
  }

  const conversation = <>
      {!embedded && !general && patient && <div className="assistant-case-identity">
        <span><strong>{patient.name}</strong><small>{visitNumber}</small></span>
      </div>}
      <div className="assistant-thread-bar">
        <Menu position="bottom-start" shadow="md" width={275} withinPortal>
          <Menu.Target>
            <Button className="assistant-thread-picker" variant="subtle" size="compact-sm" aria-label="切换对话"
              title={conversationTitle}
              disabled={!currentThread || Boolean(busy)} leftSection={<History size={15}/>} rightSection={<ChevronDown size={14}/>}>
              {conversationTitle}
            </Button>
          </Menu.Target>
          <Menu.Dropdown>
            <Menu.Label>对话记录</Menu.Label>
            <ScrollArea.Autosize mah={275} scrollbarSize={5}>
              {currentThread?.items.map(item => <Menu.Item key={item.id} onClick={() => selectThread(item.id)}
                aria-current={item.id === conversationId ? "true" : undefined}
                rightSection={item.id === conversationId ? <Check size={15}/> : null}>{item.title}</Menu.Item>)}
            </ScrollArea.Autosize>
            {conversationId && <>
              <Menu.Divider/>
              <Menu.Item leftSection={<Pencil size={15}/>} onClick={() => openDialog("rename")}>重命名</Menu.Item>
              <Menu.Item leftSection={<Trash2 size={15}/>} color="red" onClick={() => openDialog("delete")}>删除对话</Menu.Item>
            </>}
          </Menu.Dropdown>
        </Menu>
        <Group gap={5} wrap="nowrap">
          <ActionIcon variant="subtle" aria-label="对话版本" title="对话版本" disabled={!conversationId || !ready || Boolean(busy)}
            onClick={() => openDialog("history")}><History size={17}/></ActionIcon>
          <Button size="compact-sm" variant="light" disabled={!currentThread || Boolean(busy)}
            leftSection={<Plus size={16}/>} onClick={createThread}>新建对话</Button>
        </Group>
      </div>
      <Modal opened={Boolean(dialog)} onClose={() => {if (!busy) setDialog(null);}} centered
        title={{history:"对话版本", restore:"回滚对话", rename:"重命名对话", delete:"删除对话"}[dialog?.type]}
        closeOnClickOutside={!busy} closeOnEscape={!busy}>
        {dialog?.type === "history" ? <ScrollArea.Autosize mah={380} scrollbarSize={5}>
          {messages?.length ? <Timeline bulletSize={19} lineWidth={1}>
            {[...messages].reverse().map((turn, index) => <Timeline.Item key={turn.id}
              bullet={<MessageCircle size={11}/>} title={"第 " + (messages.length - index) + " 轮"}>
              <div className="assistant-checkpoint">
                <span>{turn.question}</span>
                {turn.created_at && <time>{threadDate.format(new Date(turn.created_at.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(turn.created_at) ? turn.created_at : turn.created_at + "Z"))}</time>}
                {index > 0 && <Button variant="subtle" size="compact-xs" leftSection={<RotateCcw size={13}/>}
                  onClick={() => openDialog("restore", turn)}>回滚到这里</Button>}
              </div>
            </Timeline.Item>)}
          </Timeline> : <p>暂无对话版本</p>}
        </ScrollArea.Autosize> : dialog && <form onSubmit={manageThread}>
          <Stack gap="md">
            {dialog.type === "rename" ? <TextInput data-autofocus aria-label="对话名称" value={draftTitle} maxLength={80}
              onChange={event => setDraftTitle(event.target.value)}/> : dialog.type === "delete" ?
              <p>删除「{conversationTitle}」及其中的聊天记录？</p> : <p>从「{dialog.turn.question}」创建对话版本。当前版本会保留。</p>}
            {dialogError && <Alert color="red" role="alert">{dialogError}</Alert>}
            <Group justify="flex-end">
              <Button type="button" variant="default" disabled={Boolean(busy)}
                onClick={() => dialog.type === "restore" ? openDialog("history") : setDialog(null)}>取消</Button>
              <Button type="submit" color={dialog.type === "delete" ? "red" : "xinfu"} loading={busy === "manage"}
                disabled={dialog.type === "rename" && !draftTitle.trim()}>
                {{restore:"确认回滚", rename:"保存名称", delete:"确认删除"}[dialog.type]}
              </Button>
            </Group>
          </Stack>
        </form>}
      </Modal>
      <div className="case-assistant-history">
        <div className="case-assistant-scroll" ref={scrollRef} role="log" aria-live="polite" aria-label={general ? "通用对话记录" : "病例对话记录"}>
          <div className="assistant-transcript" ref={contentRef}>
            {!ready && !error && <div role="status" className="assistant-picker-state"><Loader size="xs"/>读取对话…</div>}
            {ready && !messages.length && !pendingQuestion && <div className="case-assistant-start">
              <ThemeIcon size={49} radius={17} variant="light">{general ? <MessageCircle size={23}/> : <Stethoscope size={23}/>}</ThemeIcon>
              <h2>{general ? "开始通用对话" : "从本次就诊开始"}</h2>
              <div className="case-assistant-starters">
                {(general ? GENERAL_STARTERS : CASE_STARTERS).map(({label, query, icon:Icon}) =>
                  <Button key={label} variant="default" size="compact-md" leftSection={<Icon size={15}/>}
                    disabled={!conversationId || !effectiveModel || Boolean(busy)} onClick={() => send(query)}>{label}</Button>)}
              </div>
            </div>}
            {messages?.map(turn => <article className="case-assistant-turn" key={turn.id}>
              <p className="case-assistant-question">{turn.question}</p>
              <Reply turn={turn} busy={busy} onDecision={decide} onSource={onSource} onDocument={onDocument}/>
            </article>)}
            {pendingQuestion && <article className="case-assistant-turn"><p className="case-assistant-question">{pendingQuestion}</p>
              {liveReply?.answer ? <div aria-live="off"><Reply turn={liveReply}/></div>
                : <div role="status" className="assistant-picker-state"><Loader size="xs"/>{general ? "正在回复…" : "正在查阅病例…"}</div>}
            </article>}
          </div>
        </div>
        {!isAtBottom && <ActionIcon variant="default" radius="xl" className="case-assistant-latest" aria-label="跳到最新回复"
          onClick={() => scrollToBottom("instant")}><ArrowDown size={16}/></ActionIcon>}
      </div>
      <div className="assistant-composer-area">
        {error && <Alert color="red" role="alert" p={9}>{error}{!ready && <Button variant="subtle" size="compact-xs" onClick={() => {
          setError(""); setAttempt(value => value + 1);
        }}>重试</Button>}</Alert>}
        {!effectiveModel && ready && <Alert color="gray" p={9}>模型未连接</Alert>}
        <Paper withBorder component="form" className="case-assistant-composer" onSubmit={event => {
          event.preventDefault(); send(input.trim());
        }}>
          <Textarea aria-label={general ? "输入问题" : "输入病例问题或修改"} placeholder={general ? "输入问题…" : "输入问题或查找病例依据…"}
            disabled={!conversationId}
            maxLength={3000} minRows={2} maxRows={5} autosize variant="unstyled" value={input} onChange={event => setDraft(event.target.value)}
            onKeyDown={event => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
                event.preventDefault(); send(input.trim());
              }
            }}/>
          <Group justify="space-between" wrap="nowrap" className="case-assistant-composer-tools">
            <Select aria-label="选择推理模型" size="xs" variant="unstyled" allowDeselect={false}
              className="case-assistant-model" value={effectiveModel || null}
              data={availableModels.map(item => ({value:item.id,label:item.label}))}
              disabled={Boolean(busy) || !availableModels.length}
              onChange={general ? setPublicModel : setCaseModel}/>
            {!general && id && <Button type="button" variant="subtle" size="compact-xs"
              leftSection={<FileText size={14}/>} disabled={!conversationId || !ready || Boolean(busy)}
              onClick={() => send("生成本次就诊的病例报告文件", "visit_report")}>生成报告</Button>}
            <ActionIcon type="submit" color="xinfu" size={36} radius="xl" aria-label="发送"
              disabled={!conversationId || !ready || !effectiveModel || !input.trim() || Boolean(busy)}><ArrowUp size={20}/></ActionIcon>
          </Group>
        </Paper>
      </div>
  </>;
  if (embedded) return <div className="case-assistant"><div className="assistant-session-panel">{conversation}</div></div>;

  return <Tabs value={scope} variant="pills" className="case-assistant" onChange={value => {
    if (value && !busy) {setScope(value); setError("");}
  }}>
    <div className="assistant-session">
      <Tabs.List aria-label="对话范围" className="assistant-scope-tabs">
        {id && <Tabs.Tab value="case" disabled={Boolean(busy)} leftSection={<ClipboardList size={15}/>}>本次就诊</Tabs.Tab>}
        <Tabs.Tab value="general" disabled={Boolean(busy)} leftSection={<MessageCircle size={15}/>}>通用</Tabs.Tab>
      </Tabs.List>
      <Popover opened={picker} onChange={setPicker} position="bottom-end" shadow="md" width={360}
        trapFocus withArrow classNames={{dropdown:"assistant-picker-popover"}}>
        <Popover.Target>
          <Button variant="subtle" size="compact-sm" disabled={Boolean(busy)} className="assistant-case-switch"
            onClick={() => setPicker(value => !value)} rightSection={<ChevronRight size={14}/>}>选择病例</Button>
        </Popover.Target>
        <Popover.Dropdown>
          <CaseChoices token={token} onPick={caseId => {
            setPicker(false);
            if (caseId !== id) onChooseCase(caseId);
            else setScope("case");
          }} onNewCase={() => {setPicker(false); onNewCase();}}/>
        </Popover.Dropdown>
      </Popover>
    </div>
    <Tabs.Panel value={scope} className="assistant-session-panel">{conversation}</Tabs.Panel>
  </Tabs>;
}
