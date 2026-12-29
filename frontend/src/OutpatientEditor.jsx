import React, { useEffect, useState } from "react";
import { Check, ClipboardList, Hospital, LoaderCircle } from "lucide-react";
import { request } from "./api";
import "./outpatient.css";

const IDENTITY = [["name", "姓名"], ["outpatient_no", "门诊号"], ["sex", "性别"], ["age", "年龄"], ["phone", "联系电话"]];
const HISTORY = [["chief_complaint", "主诉"], ["present_illness", "现病史"], ["medical_history", "既往史"], ["allergy_history", "过敏史"]];
const EXAM = [["lesion_site", "病灶部位"], ["morphology", "皮损形态"], ["distribution", "分布"], ["examination", "专科查体"], ["investigations", "辅助检查"]];
const PLAN = [["assessment", "临床评估"], ["plan", "诊疗与随访计划"]];
const FOLLOWUP = ["followup_interval", "上次就诊后的变化"];
const NOTE_KEYS = ["visit_type", "followup_interval", "present_illness", "morphology", "distribution", "examination", "investigations", "assessment", "plan"];
const PATIENT_KEYS = [...IDENTITY.map(([key]) => key), "chief_complaint", "lesion_site", "medical_history", "allergy_history"];
const LIMITS = {name:120, outpatient_no:80, phone:40, lesion_site:120, chief_complaint:5000, medical_history:3000, allergy_history:2000, morphology:120, distribution:120, present_illness:5000, examination:5000};
const SYMPTOMS = {itch:"瘙痒", hurt:"疼痛", bleed:"出血", grew:"近期增大", changed:"近期变化", skin_cancer_history:"皮肤癌病史", cancer_history:"其他癌症病史"};

export function VisitSummary({patient}) {
  const fields = {...patient, ...patient.visit_note};
  const rows = [...HISTORY.slice(1), ...EXAM.slice(1), FOLLOWUP, ...PLAN].filter(([k]) => fields[k]);
  if (!rows.length) return null;
  return <section className="detail-card visit-summary"><h3>{fields.visit_type === "followup" ? "复诊记录" : "门诊记录"}</h3>
    <dl>{rows.map(([k,label]) => <div key={k}><dt>{label}</dt><dd>{fields[k]}</dd></div>)}</dl></section>;
}

export default function OutpatientEditor({token, patient, initial, onSaved, onCancel, submitLabel, version, onConflict}) {
  const [values, setValues] = useState(() => ({visit_type:"first", ...initial, ...patient, ...patient?.visit_note}));
  const [profile, setProfile] = useState(patient?.clinical_profile?.region ? patient.clinical_profile : null);
  const [hospital, setHospital] = useState(false);
  const [encounter, setEncounter] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    if (!patient) request("/v1/hospital/connection", {}, token).then(v => { if (active) setHospital(v.fhir); }).catch(() => {});
    return () => { active = false; };
  }, [token, patient]);
  function set(key, value) { setValues(current => ({...current, [key]:value})); }
  async function preview() {
    setBusy(true); setError("");
    try {
      const record = await request(`/v1/hospital/encounters/${encodeURIComponent(encounter.trim())}/preview`, {method:"POST"}, token);
      setValues(current => ({...current, ...record}));
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  async function submit(event) {
    event.preventDefault(); setError(""); setBusy(true);
    const payload = Object.fromEntries(PATIENT_KEYS.map(k => [k, String(values[k] ?? "").trim()]));
    payload.age = Number(payload.age);
    payload.visit_note = Object.fromEntries(NOTE_KEYS.map(k => [k, values[k] || ""]));
    payload.visit_note.template_version = values.visit_type === "followup" ? "skin-followup@1" : "skin-first@1";
    if (profile) {
      if (!["男", "女"].includes(payload.sex)) {
        setError("请核对原图文分析记录中的性别"); setBusy(false); return;
      }
      payload.clinical_profile = {...profile, age:payload.age, gender:payload.sex === "男" ? "MALE" : "FEMALE"};
    }
    try {
      const saved = await request(patient ? `/v1/cases/${patient.case_id}` : "/v1/outpatient-cases", {
        method:patient ? "PUT" : "POST", body:JSON.stringify(payload), headers:version ? {"If-Match":`"${version}"`} : undefined
      }, token);
      onSaved(saved);
    } catch (err) { setError(err.message); if (err.status === 409) onConflict?.(err.message); } finally { setBusy(false); }
  }
  function field([key,label]) {
    const props = {"aria-label":label, value: values[key] ?? "", onChange: e => set(key, e.target.value),
      required:["name","outpatient_no","sex","age","chief_complaint"].includes(key), maxLength:LIMITS[key] || 3000};
    const compact = IDENTITY.some(([k]) => k === key) || ["lesion_site","morphology","distribution"].includes(key);
    return <label key={key} className={compact ? "" : "visit-wide"}>{label}
      {key === "sex" ? <select {...props}><option value="">请选择</option>{["男","女","其他"].map(v => <option key={v}>{v}</option>)}</select>
      : compact ? <input {...props} type={key === "age" ? "number" : key === "phone" ? "tel" : "text"} min={key === "age" ? 0 : undefined} max={key === "age" ? 130 : undefined}/>
      : <textarea {...props} rows={2}/>}</label>;
  }
  return <form className="visit-editor" onSubmit={submit} autoComplete="off">
    <header><div><ClipboardList size={20}/><h2>皮肤科门诊病历</h2></div><label>就诊类型<select aria-label="就诊类型" value={values.visit_type} onChange={e => set("visit_type", e.target.value)}><option value="first">初诊</option><option value="followup">复诊</option></select></label></header>
    {hospital && <fieldset><legend><Hospital size={16}/>院内就诊记录</legend><div className="visit-import"><label>就诊资源编号<input value={encounter} onChange={e=>setEncounter(e.target.value)} /></label><button type="button" disabled={busy || !encounter.trim()} onClick={preview}>读取就诊信息</button></div></fieldset>}
    {[[ "患者与就诊信息", IDENTITY ], ["主诉与病史", values.visit_type === "followup" ? [...HISTORY, FOLLOWUP] : HISTORY], ["皮肤科检查", EXAM], ["评估与处理", PLAN]].map(([name, fields]) =>
      <fieldset key={name}><legend>{name}</legend><div className="visit-fields">{fields.map(field)}</div></fieldset>)}
    {profile && <fieldset><legend>病灶测量与症状</legend><div className="visit-fields">
      {Object.entries(SYMPTOMS).map(([k,label]) => <label key={k}>{label}<select value={String(profile[k])} onChange={e=>setProfile({...profile,[k]:e.target.value === "true"})}><option value="true">有</option><option value="false">无</option></select></label>)}
      {[["diameter_1","长径（mm）"],["diameter_2","短径（mm）"]].map(([k,label]) => <label key={k}>{label}<input type="number" required min=".01" max="200" step="any" value={profile[k]} onChange={e=>setProfile({...profile,[k]:e.target.value})}/></label>)}
    </div></fieldset>}
    {error && <p role="alert" className="form-error">{error}</p>}
    <footer><button type="button" onClick={onCancel}>取消</button><button className="primary" type="submit" disabled={busy}>{busy ? <LoaderCircle size={15} className="spin"/> : <Check size={15}/>} {submitLabel || "保存病历"}</button></footer>
  </form>;
}
