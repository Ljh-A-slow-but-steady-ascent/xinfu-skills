const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const origin = process.env.XINFU_WORKBENCH_URL || "http://127.0.0.1:8501";
const photoPath = "third_party/DermFM-Zero/examples/PAT_8_15_820.png";
const scan = {
  name: "transfer-note.png",
  mimeType: "image/png",
  buffer: execFileSync(process.env.XINFU_TEST_PYTHON || ".local/web/bin/python", [
    "-c", "import sys; from backend.app.services.encounter_ocr import simulated_scan; sys.stdout.buffer.write(simulated_scan())",
  ]),
};

async function verify() {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, reducedMotion: "reduce" });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));

  let headers;
  let caseId;
  const raw = (path, options = {}) => context.request.fetch(origin + path, { headers, ...options });
  const request = async (path, options) => {
    const response = await raw(path, options);
    assert.ok(response.ok(), `${path} returned ${response.status()}`);
    return response.json();
  };
  const post = (path, data) => request(path, { method: "POST", data });
  const encounterView = (tab, material) => {
    const args = new URLSearchParams({ case: caseId, tab });
    if (material) args.set("material", material);
    return page.goto(origin + "/#encounter?" + args, { waitUntil: "domcontentloaded" });
  };
  const waitPost = path => page.waitForResponse(response =>
    new URL(response.url()).pathname === path && response.request().method() === "POST", { timeout: 60000 });
  async function waitForRank(phenotypes, jobId) {
    for (let round = 0; round < 130; round++) {
      const state = await request(phenotypes);
      assert.equal(state.job?.job_id, jobId);
      assert.notEqual(state.job.status, "FAILED", state.job.error);
      if (state.job.status === "COMPLETED") return state;
      await new Promise(resolve => setTimeout(resolve, 850));
    }
    assert.fail("LIRICAL ranking did not complete");
  }

  try {
    const login = await post("/v1/auth/login", {
      username: process.env.XINFU_ADMIN_USERNAME, password: process.env.XINFU_ADMIN_PASSWORD,
    });
    headers = { Authorization: "Bearer " + login.access_token };
    await context.addInitScript(token => sessionStorage.setItem("xinfu_auth_token", token), login.access_token);
    const catalog = await request("/v1/extensions");
    assert.ok(catalog.plugins.phenotype);
    assert.ok(!catalog.plugins.report && !catalog.skills["cited-report"]);

    const visit = await post("/v1/outpatient-cases", {
      name: "就诊流程验收", outpatient_no: "QA-ARCHIVE-" + randomUUID().slice(0, 12), sex: "其他", age: 12,
      chief_complaint: "日晒后出现面部红斑", visit_note: { present_illness: "间歇出现面部红斑。" },
    });
    caseId = visit.case_id;
    const root = "/v1/encounters/" + caseId;
    const phenotypes = "/v1/cases/" + caseId + "/phenotypes";
    const file = async (kind, payload) => request(root + "/materials", { method: "POST", multipart: { kind, file: payload } });
    const uploadedScan = await file("scan", scan);
    const photo = await file("photo", { name: "public-lesion.png", mimeType: "image/png", buffer: require("node:fs").readFileSync(photoPath) });
    assert.equal(photo.kind, "photo");
    await encounterView("materials", uploadedScan.id);
    const extract = waitPost(root + "/materials/" + uploadedScan.id + "/extract");
    await page.getByRole("button", { name: "提取病史文字", exact: true }).click();
    const extraction = await extract;
    assert.ok(extraction.ok(), "local OCR returned " + extraction.status());
    const line = (await extraction.json()).data.lines.find(item => /sun exposure/i.test(item.text));
    assert.ok(line && line.bbox.length === 4);
    const row = page.locator(".enc-ocr-lines li").filter({ hasText: line.text });
    await row.getByRole("button", { name: /定位原文/ }).click();
    await page.getByRole("img", { name: "扫描件原页第 1 页" }).waitFor();
    await row.getByRole("button", { name: "确认入病历", exact: true }).click();
    await row.getByRole("button", { name: "已写入", exact: true }).waitFor();
    assert.match((await request(root)).patient.visit_note.present_illness, /sun exposure/i);

    assert.deepEqual((await request(phenotypes + "/suggestions")).questions, []);
    const confirm = (hpo, status) => request(phenotypes + "/" + encodeURIComponent(hpo), { method: "PUT", data: { status } });
    assert.deepEqual((await request(phenotypes)).observations, []);
    await encounterView("phenotypes");
    const suggested = page.getByRole("region", { name: "病历推荐表型", exact: true });
    const photosensitivity = suggested.getByRole("group", { name: "皮肤光敏", exact: true }).locator("..");
    assert.match(await photosensitivity.locator("blockquote").textContent(), /日晒后出现面部红斑/);
    assert.equal(await page.getByRole("textbox", { name: "查找表型", exact: true }).isVisible(), false);
    const confirmation = page.waitForResponse(response => response.request().method() === "PUT" &&
      decodeURIComponent(new URL(response.url()).pathname) === phenotypes + "/HP:0000992");
    await photosensitivity.getByRole("button", { name: "已确认有", exact: true }).click();
    const recorded = await confirmation;
    assert.ok(recorded.ok());
    assert.equal(recorded.request().postDataJSON().source_type, "history");
    let first = await waitForRank(phenotypes, (await recorded.json()).job.job_id);
    let questions = (await request(phenotypes + "/suggestions")).questions;
    if (!questions.length) {
      first = await waitForRank(phenotypes, (await confirm("HP:0001480", "present")).job.job_id);
      questions = (await request(phenotypes + "/suggestions")).questions;
    }
    assert.ok(questions.length > 0);
    const chosen = questions[0];
    assert.ok(chosen.information_gain > 0 && chosen.ranking_job_id === first.job.job_id);

    await encounterView("materials", photo.id);
    const beforePhoto = await request(phenotypes);
    const analyzePath = root + "/materials/" + photo.id + "/analyze";
    const analysis = waitPost(analyzePath);
    await page.getByRole("button", { name: "分析照片", exact: true }).click();
    const analysisResponse = await analysis;
    assert.equal(analysisResponse.status(), 202);
    const { run_id: runId } = await analysisResponse.json();
    await page.getByRole("button", { name: "结合病史查依据", exact: true }).waitFor({ timeout: 135000 });
    const execution = await request("/v1/agent/runs/" + runId);
    assert.equal(execution.status, "COMPLETED", execution.message);
    assert.ok(execution.result.clinical.package.top_predictions.length);
    assert.ok(execution.events.some(event => event.node === "xinfu_visual"));
    assert.equal(await page.locator('.enc-candidates [aria-pressed="true"]').count(), 0);
    const afterPhoto = await request(phenotypes);
    assert.deepEqual(afterPhoto.observations, beforePhoto.observations);
    assert.equal(afterPhoto.job?.job_id, beforePhoto.job?.job_id);

    const lookup = waitPost("/v1/knowledge/agentic-evidence");
    await page.getByRole("button", { name: "结合病史查依据", exact: true }).click();
    const evidenceRequest = await lookup;
    assert.ok(evidenceRequest.ok());
    assert.equal(evidenceRequest.request().postDataJSON().intent, "case");
    assert.ok(evidenceRequest.request().postDataJSON().entity_ids.every(id => id.startsWith("HP:")));
    const evidence = page.getByRole("region", { name: "图谱与文献联合检索" });
    const link = evidence.getByRole("link", { name: "查看引用片段", exact: true }).first();
    await link.waitFor({ timeout: 120000 });
    const { run_id: evidenceId } = await evidenceRequest.json();
    const proof = await request("/v1/agent/runs/" + evidenceId);
    assert.equal(proof.status, "COMPLETED", proof.message);
    assert.ok(proof.events.some(event => event.node === "xinfu_case"));
    const citation = proof.result.clinical.public_evidence.literature[0];
    const chunk = await request(`/v1/knowledge/chunks/${encodeURIComponent(citation.id)}?index_version=${encodeURIComponent(citation.index_version)}`);
    assert.ok(chunk.content.includes(citation.quote));
    await link.click();
    await page.getByRole("region", { name: "资料片段", exact: true }).waitFor();

    await encounterView("materials", photo.id);
    await page.locator(".enc-candidates button:enabled").first().click();
    await page.locator("[data-visual-candidate=true]").filter({hasText:/图像候选 ·/}).waitFor();
    assert.equal(await page.locator('.enc-candidates [aria-pressed="true"]').count(), 1);
    assert.deepEqual((await request(phenotypes)).observations, beforePhoto.observations);

    await encounterView("phenotypes");
    const questionsPanel = page.getByRole("region", { name: "下一步追问", exact: true });
    const card = questionsPanel.locator(".enc-followup").filter({ hasText: chosen.question });
    const saved = page.waitForResponse(response => response.request().method() === "PUT" &&
      decodeURIComponent(new URL(response.url()).pathname) === phenotypes + "/" + chosen.hpo_id);
    await card.getByRole("button", { name: "明确无", exact: true }).click();
    const answer = await saved;
    assert.ok(answer.ok());
    assert.equal(answer.request().postDataJSON().ranking_job_id, first.job.job_id);
    const nextId = (await answer.json()).job.job_id;
    assert.notEqual(nextId, first.job.job_id);
    await waitForRank(phenotypes, nextId);
    const state = await request(root);
    assert.deepEqual(state.rankings.slice(0, 2).map(job => job.job_id), [nextId, first.job.job_id]);
    assert.ok(state.rankings[0].input.phenopacket.phenotypicFeatures.some(x => x.type.id === chosen.hpo_id && x.excluded));

    await page.getByRole("heading", { name: "排序结果对比", exact: true }).waitFor();
    await page.getByRole("columnheader", { name: "前次排名", exact: true }).waitFor();
    assert.ok(new URL(page.url()).hash.startsWith("#encounter?"));
    const rows = page.locator(".enc-ranking tr.changed");
    const rankedList = job => job.result.skin_candidates?.length ? job.result.skin_candidates : job.result.candidates;
    const before = new Map(rankedList(state.rankings[1]).map(item => [item.id, item.rank]));
    const after = new Map(rankedList(state.rankings[0]).map(item => [item.id, item.rank]));
    const movement = [...new Set([...before.keys(), ...after.keys()])].filter(id => before.get(id) !== after.get(id));
    if (movement.length) await rows.first().waitFor();
    assert.equal(await rows.count(), movement.length);
    await page.getByRole("button", { name: "确认并提交病历", exact: true }).click();
    const submitting = waitPost(root + "/submit");
    await page.getByRole("button", { name: "确认提交病历", exact: true }).click();
    const submission = await submitting;
    assert.ok(submission.ok());
    const receipt = await submission.json();
    await page.getByText(receipt.receipt_id, { exact: false }).first().waitFor();
    assert.deepEqual(await post(root + "/submit", { version: receipt.version }), receipt);
    assert.deepEqual((await request(root)).reports, []);

    await page.getByRole("button", { name: "病例助手", exact: true }).click();
    const assistant = page.locator("#encounter-assistant");
    const documentResponse = waitPost(root + "/assistant");
    await assistant.getByRole("button", { name: "生成报告", exact: true }).click();
    const produced = await documentResponse;
    assert.equal(produced.status(), 201);
    const { document } = await produced.json();
    assert.ok(document.document_id);
    await assistant.getByRole("button", { name: "打开可编辑报告", exact: true }).click();
    await page.getByRole("heading", { name: "皮肤科就诊报告", exact: true }).waitFor();
    await page.getByRole("button", { name: "编辑", exact: true }).click();
    const body = page.getByRole("textbox", { name: "文档正文", exact: true });
    const original = await body.inputValue();
    assert.match(original, /本次就诊查阅资料/);
    await body.fill(original + "\n医生补充：已核对。\n");
    await page.getByRole("button", { name: "保存新版本", exact: true }).click();
    await page.getByText("已保存第 2 版", { exact: true }).waitFor();
    const resultDoc = await request("/v1/agent/documents/" + document.document_id);
    assert.equal(resultDoc.case_id, caseId);
    assert.match(resultDoc.content, /医生补充：已核对/);
    await page.getByRole("button", { name: "返回本次就诊", exact: true }).click();
    await page.getByRole("heading", { name: "本次就诊文档", exact: true }).waitFor();
    assert.ok((await request(root)).documents.some(item => item.id === document.document_id && item.revision === 2));
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({
      ocr: true, predictions: execution.result.clinical.package.top_predictions.length,
      citations: proof.result.clinical.public_evidence.literature.length, followUp: chosen.hpo_id,
      rankingRuns: 2, changedRanks: movement.length, documentRevision: resultDoc.revision, receipt: receipt.receipt_id, idempotent: true,
    }));
  } finally {
    if (caseId) {
      const removed = await raw("/v1/cases/" + caseId, { method: "DELETE", data: { confirm_case_id: caseId } });
      assert.ok(removed.ok(), "temporary encounter cleanup returned " + removed.status());
    }
    await browser.close();
  }
}

verify().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
