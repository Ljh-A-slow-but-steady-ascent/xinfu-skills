import React from "react";
import { Avatar, Badge, Button, Paper, Tabs, ThemeIcon, UnstyledButton } from "@mantine/core";
import {
  ArrowLeft, Check, ChevronRight, ClipboardList, FileText, GitBranch, Image,
  Maximize2, MessageSquare, Minimize2,
} from "lucide-react";
import "./encounter-chrome.css";

const SECTIONS = [
  {id:"note",title:"门诊病历",icon:ClipboardList},
  {id:"materials",title:"照片与附件",icon:Image},
  {id:"phenotypes",title:"线索与依据",icon:GitBranch},
];

export function EncounterHeader({
  headerRef, assistantRef, patient, visitNumber, archived, assistantOpen, assistantControls, focus,
  onBack, onAssistant, onFocus, onSubmit,
}) {
  const visitType = patient.visit_note?.visit_type === "followup" ? "复诊" : "初诊";
  const description = [patient.sex, typeof patient.age === "number" ? patient.age + " 岁" : ""].filter(Boolean).join(" · ");
  return <header className="encounter-header" ref={headerRef}>
    <Button variant="subtle" size="compact-sm" className="encounter-back" leftSection={<ArrowLeft size={15}/>} onClick={onBack}>
      临床工作台
    </Button>
    <div className="encounter-heading-row">
      <div className="encounter-identity">
        <Avatar size={48} radius={13} color="xinfu" variant="light" aria-hidden="true">
          {patient.name?.trim().at(0) || <ClipboardList size={22}/>}
        </Avatar>
        <div>
          <div className="encounter-heading">
            <h1>{patient.name}</h1>
            <Badge color="xinfu" size="sm" variant="light">{visitType}</Badge>
          </div>
          <dl className="encounter-identifiers">
            <div><dt>患者标识</dt><dd>{patient.outpatient_no || "—"}</dd></div>
            <div><dt>就诊号</dt><dd>{visitNumber}</dd></div>
            {description && <div><dt className="encounter-sr-only">基本信息</dt><dd>{description}</dd></div>}
          </dl>
        </div>
      </div>
      <div className="encounter-header-actions">
        <Button size="compact-md" variant={assistantOpen ? "light" : "default"} ref={assistantRef}
          aria-expanded={assistantOpen} aria-controls={assistantControls}
          leftSection={<MessageSquare size={16}/>} onClick={onAssistant}>病例助手</Button>
        <Button size="compact-md" variant="default" aria-pressed={focus}
          leftSection={focus ? <Minimize2 size={15}/> : <Maximize2 size={15}/>} onClick={onFocus}>
          {focus ? "退出专注" : "专注视图"}
        </Button>
        <Button size="compact-md" className="encounter-submit-button" leftSection={archived ? <Check size={16}/> : <FileText size={16}/>} onClick={onSubmit}>
          {archived ? "查看提交回执" : "确认并提交病历"}
        </Button>
      </div>
    </div>
  </header>;
}

export function EncounterTabs({active, onChange, children}) {
  return <Tabs value={active} onChange={value => {if (value) onChange(value);}} keepMounted={false} className="encounter-tabs">
    <Tabs.List aria-label="就诊模块" className="encounter-tab-list">
      {SECTIONS.map(({id,title,icon:Icon}) => <Tabs.Tab value={id} leftSection={<Icon size={16}/>} key={id}>{title}</Tabs.Tab>)}
    </Tabs.List>
    {SECTIONS.map(({id}) => <Tabs.Panel value={id} className="encounter-tab-panel" key={id}>
      {active === id && children}
    </Tabs.Panel>)}
  </Tabs>;
}

export function EncounterOverview({materialCount, confirmedCount, active, onChange}) {
  const items = [
    {id:"materials",icon:Image,label:"照片与附件",value:materialCount + " 份"},
    {id:"phenotypes",icon:GitBranch,label:"已核对表型",value:confirmedCount + " 项"},
  ];
  return <Paper withBorder component="aside" className="encounter-overview" aria-label="就诊概览">
    <h2>本次就诊</h2>
    <ul>{items.map(({id,icon:Icon,label,value}) => <li key={id}>
      <UnstyledButton className="encounter-overview-item" aria-current={active === id ? "page" : undefined}
        onClick={() => onChange(id)}>
        <ThemeIcon size={34} variant="light" radius={9}><Icon size={17}/></ThemeIcon>
        <span><strong>{label}</strong><small>{value}</small></span>
        <ChevronRight size={15} aria-hidden="true"/>
      </UnstyledButton>
    </li>)}</ul>
  </Paper>;
}
