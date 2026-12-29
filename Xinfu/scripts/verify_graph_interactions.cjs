const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const assert = require("node:assert/strict"),
  fs = require("fs"),
  path = require("path");
const base = "http://127.0.0.1:8501",
  out = path.resolve("artifacts/graph-review"),
  metrics = {};
(async () => {
  fs.mkdirSync(".local/atlas-run", { recursive: true });
  const browser = await chromium.launch(),
    ctx = await browser.newContext({
      viewport: { width: 1536, height: 1000 },
      recordVideo: {
        dir: ".local/atlas-run",
        size: { width: 1536, height: 1000 },
      },
    });
  const login = await ctx.request.post(base + "/v1/auth/login", {
    data: {
      username: process.env.XINFU_ADMIN_USERNAME,
      password: process.env.XINFU_ADMIN_PASSWORD,
    },
  });
  const token = (await login.json()).access_token;
  assert.ok(token);
  const auth = { Authorization: "Bearer " + token };
  const res = await ctx.request.post(base + "/v1/outpatient-cases", {
    headers: auth,
    data: {
      name: "图谱验收示例",
      age: 12,
      sex: "其他",
      outpatient_no: "GRAPH-" + Date.now(),
      chief_complaint: "教学随访记录",
      visit_note: { visit_type: "followup", examination: "教学用皮损记录" },
    },
  });
  assert.equal(res.status(), 201);
  const id = (await res.json()).case_id;
  await ctx.addInitScript((t) => {
    if (location.origin === "http://127.0.0.1:8501")
      sessionStorage.setItem("xinfu_auth_token", t);
  }, token);
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  const errors = [],
    writes = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("request", (r) => {
    if (
      r.url().includes("/v1/cases/") &&
      ["POST", "PUT", "PATCH", "DELETE"].includes(r.method())
    )
      writes.push([r.method(), r.url()]);
  });
  const video = p.video(),
    videoPath = await video.path(),
    svg = p.locator(".atlas-hit-layer");
  const delay = (ms) => p.waitForTimeout(ms);
  const node = (k) => svg.locator('[data-node="' + k + '"]');
  const perf = () => p.evaluate(() => performance.now());
  async function snap() {
    return await svg.evaluate((el) => ({ ...el.dataset }));
  }
  async function settled() {
    await delay(90);
    await p.waitForFunction(
      () =>
        document.querySelector(".atlas-hit-layer")?.dataset.settled === "true",
    );
  }
  async function search(q, heading) {
    await p.getByRole("textbox", { name: "搜索图谱条目" }).fill(q);
    await p.getByRole("button", { name: "搜索", exact: true }).click();
    await p.getByRole("heading", { name: heading, exact: true }).waitFor();
    await settled();
  }
  async function atNode(id) {
    const b = await node(id).locator(":scope > circle").boundingBox();
    return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
  }
  async function atEdge(el) {
    return el.evaluate((e) => {
      for (const k of [0.52, 0.43, 0.6, 0.35, 0.68, 0.25, 0.75]) {
        const pt = e
          .getPointAtLength(e.getTotalLength() * k)
          .matrixTransform(e.getScreenCTM());
        if (document.elementFromPoint(pt.x, pt.y) === e)
          return { x: pt.x, y: pt.y };
      }
      throw Error("no visible edge hit");
    });
  }
  async function pointClick(pt) {
    await p.mouse.move(pt.x, pt.y, { steps: 8 });
    await delay(500);
    await p.mouse.click(pt.x, pt.y);
  }
  async function putCursor() {
    await p.evaluate(() => {
      const c = document.createElement("div");
      c.setAttribute("aria-hidden", "true");
      c.style.cssText =
        "position:fixed;z-index:99999;pointer-events:none;width:13px;height:13px;border-radius:50%;border:2px solid #008371b5;background:#e9fffb55;transform:translate(-50%,-50%);left:-40px";
      document.body.append(c);
      document.addEventListener("pointermove", (e) => {
        c.style.left = e.clientX + "px";
        c.style.top = e.clientY + "px";
      });
    });
  }
  try {
    await p.goto(base + "/#knowledge");
    await putCursor();
    await svg.locator("[data-node]").first().waitFor();
    metrics.coldGraphMs = Math.round(await perf());
    await settled();
    metrics.global = await snap();
    await delay(650);
    await node("ORPHA:79353").locator(":scope > circle").click();
    await p.getByRole("heading", { name: "表皮疾病", exact: true }).waitFor();
    await delay(450);
    await p.getByRole("button", { name: "上一视角" }).click();
    await p
      .getByRole("heading", { name: "罕见皮肤病目录", exact: true })
      .waitFor();
    const start = await perf();
    await search("XP", "色素性干皮病");
    metrics.xp = await snap();
    metrics.xpSettledMs = Math.round((await perf()) - start);
    await p.getByRole("button", { name: "两跳", exact: true }).click();
    await p.waitForFunction(
      (n) =>
        Number(document.querySelector(".atlas-hit-layer").dataset.nodes) > n,
      Number(metrics.xp.nodes),
    );
    await settled();
    metrics.two = await snap();
    // Exercise a representative expanded layout; frame intervals measured in the actual browser.
    await svg.scrollIntoViewIfNeeded();
    const bcc = await atNode("DX:bcc");
    await p.mouse.move(bcc.x, bcc.y);
    await delay(800);
    assert.ok((await svg.locator('[data-node][data-lit="true"]').count()) > 1);
    assert.ok((await svg.locator('[data-node][data-lit="false"]').count()) > 0);
    const box = await svg.boundingBox();
    const mid = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    await p.mouse.move(mid.x, mid.y);
    await p.mouse.wheel(0, 600);
    await delay(250);
    await p.mouse.wheel(0, 600);
    await delay(250);
    metrics.far = await snap();
    for (let i = 0; i < 4; i++) {
      await p.mouse.wheel(0, -160);
      await delay(100);
    }
    metrics.near = await snap();
    assert.ok(+metrics.near.labels > +metrics.far.labels);
    await p.getByRole("button", { name: "适应当前子图", exact: true }).click();
    await delay(480);
    const before = await atNode("DX:bcc");
    await p.mouse.move(before.x, before.y);
    await p.mouse.down();
    await p.evaluate(() => {
      window.frameSample = [];
      window.sampling = true;
      let last;
      const f = (t) => {
        if (last) window.frameSample.push(t - last);
        last = t;
        if (window.sampling) requestAnimationFrame(f);
      };
      requestAnimationFrame(f);
    });
    for (let i = 1; i <= 40; i++) {
      await p.mouse.move(before.x + i * 0.8, before.y + i * 0.35);
      await delay(14);
    }
    await p.mouse.up();
    const times = await p.evaluate(() => {
      window.sampling = false;
      return window.frameSample.sort((a, b) => a - b);
    });
    metrics.dragMs = {
      frames: times.length,
      median: times[Math.floor(times.length * 0.5)],
      p95: times[Math.floor(times.length * 0.95)],
    };
    assert.ok(!(await p.locator(".kg-selection").count()));
    const dragged = await atNode("DX:bcc");
    assert.ok(Math.hypot(dragged.x - before.x, dragged.y - before.y) > 12);
    await p.getByLabel("节点类型").selectOption("disease");
    await p.waitForFunction(
      () => document.querySelectorAll(".atlas-node").length < 25,
    );
    await settled();
    const filtered = await atNode("DX:bcc");
    assert.ok(Math.hypot(filtered.x - dragged.x, filtered.y - dragged.y) < 2);
    await p.getByLabel("节点类型").selectOption("");
    await p.waitForFunction(
      (n) => document.querySelectorAll(".atlas-node").length === n,
      Number(metrics.two.nodes),
    );
    await settled();
    const risk = svg.locator(
      'path[aria-label="色素性干皮病 → 发生风险升高 → 基底细胞癌"]',
    );
    const rr = await risk.getAttribute("data-edge");
    const at = await atNode("DX:bcc");
    await p.mouse.move(at.x, at.y);
    await delay(600);
    await pointClick(await atEdge(risk));
    await p.mouse.move(box.x + 12, box.y + 12);
    await p
      .locator('.kg-associations tr.selected[data-edge-row="' + rr + '"]')
      .waitFor();
    await p.getByText("Greatly increased risk", { exact: false }).waitFor();
    await delay(850);
    const xpCamera = await snap();
    const parentCoords = await node("DX:bcc").getAttribute("transform");
    const link = p.locator(".kg-source a");
    assert.match(await link.getAttribute("href"), /20301571/);
    const opened = p.waitForEvent("popup");
    await link.click();
    const source = await opened;
    metrics.sourceUrl = source.url();
    await source.close();
    await p
      .locator(".kg-direction")
      .getByRole("button", { name: "基底细胞癌", exact: true })
      .click();
    await p.getByRole("heading", { name: "基底细胞癌", exact: true }).waitFor();
    await settled();
    await svg.scrollIntoViewIfNeeded();
    await delay(250);
    await settled();
    const rev = await atEdge(risk);
    await pointClick(rev);
    await p.locator(".kg-direction").waitFor();
    assert.match(
      await p.locator(".kg-direction").innerText(),
      /色素性干皮病[\s\S]*发生风险升高[\s\S]*基底细胞癌/,
    );
    await delay(750);
    await p.getByRole("button", { name: "上一视角" }).click();
    await p
      .getByRole("heading", { name: "色素性干皮病", exact: true })
      .waitFor();
    await settled();
    await delay(400);
    assert.equal((await snap()).zoom, xpCamera.zoom);
    assert.equal(await node("DX:bcc").getAttribute("transform"), parentCoords);
    await p.locator('tr.selected[data-edge-row="' + rr + '"]').waitFor();
    await p.getByRole("button", { name: "全局图", exact: true }).click();
    await search("营养不良型大疱性表皮松解症", "营养不良型大疱性表皮松解症");
    await svg.scrollIntoViewIfNeeded();
    await pointClick(await atNode("HP:0000987"));
    await p
      .locator(".kg-source blockquote")
      .getByText(/heals with scarring/)
      .waitFor();
    await delay(650);
    await p.getByRole("button", { name: "选择病例", exact: true }).click();
    await p.getByLabel("本账号的病例").selectOption(id);
    await p.getByRole("button", { name: "关联病例", exact: true }).click();
    const obs = p
      .locator(".kg-observation")
      .filter({ hasText: "HP:0000987" })
      .first();
    await obs.getByRole("button", { name: "已确认有" }).waitFor();
    assert.deepEqual(writes, []);
    const read = await ctx.request.get(
      base + "/v1/cases/" + id + "/phenotypes",
      { headers: auth },
    );
    assert.deepEqual((await read.json()).observations, []);
    await obs.getByRole("button", { name: "已确认有" }).click();
    await p
      .locator('.atlas-node[data-node="HP:0000987"][data-status="present"]')
      .waitFor();
    assert.equal(writes.length, 1);
    assert.equal(writes[0][0], "PUT");
    await p
      .locator(".kg-associations tr")
      .filter({ hasText: "瘢痕形成" })
      .locator('[data-status="present"]')
      .first()
      .waitFor();
    await delay(700);
    await svg.scrollIntoViewIfNeeded();
    await p.getByRole("button", { name: "切换图谱明暗" }).click();
    await delay(650);
    await obs.scrollIntoViewIfNeeded();
    await delay(650);
    await p.goto(
      base + "/#knowledge?entity=ORPHA%3A178551&node=ORPHA%3A171901",
    );
    await putCursor();
    await p.locator(".atlas-surface.is-pair").waitFor();
    await settled();
    const names = await p.locator(".atlas-node .atlas-label").allTextContents();
    assert.deepEqual(names, [
      "Aggressive primary cutaneous T-cell lymphoma",
      "Primary cutaneous T-cell lymphoma",
    ]);
    const pairHeight = (await p.locator(".atlas-surface").boundingBox()).height;
    assert.ok(pairHeight >= 240 && pairHeight <= 280);
    const left = await atNode("ORPHA:178551"),
      right = await atNode("ORPHA:171901");
    assert.ok(Math.abs(left.y - right.y) < 1 && right.x - left.x > 200);
    await p.mouse.move(right.x, right.y);
    await node("ORPHA:171901").locator(".atlas-expand").waitFor();
    await delay(600);
    const relation = p.locator("text.pair-relation");
    await relation.click();
    const row = p.locator("tr[data-edge-row]").first();
    await p.waitForFunction(() =>
      document
        .querySelector("tr[data-edge-row]")
        ?.classList.contains("selected"),
    );
    assert.equal(
      await p
        .locator(".kg-direction")
        .innerText()
        .then((s) => s.includes("属于")),
      true,
    );
    await row.getByRole("button", { name: "属于", exact: true }).click();
    await p.waitForFunction(() => location.hash.includes("edge="));
    assert.equal(await p.locator("tr[data-edge-row].selected").count(), 1);
    assert.equal(await relation.getAttribute("data-active"), "true");
    await p.mouse.move(left.x, left.y - 60);
    await delay(800);
    metrics.pair = {
      names,
      surfaceHeight: pairHeight,
      desktopSideBySide:
        (await p.locator(".kg-associations").boundingBox()).x > right.x,
      layouts: {},
    };
    for (const width of [940, 390]) {
      await p.setViewportSize({ width, height: width === 940 ? 1000 : 844 });
      await delay(450);
      const a = await p.locator(".atlas-surface").boundingBox(),
        t = await p.locator(".kg-associations").boundingBox();
      assert.ok(t.y >= a.y + a.height);
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      metrics.pair.layouts[width] = { stacked: true, height: a.height };
    }
    await p.setViewportSize({ width: 1536, height: 1000 });
    await delay(500);
    await node("ORPHA:171901").focus();
    await p.keyboard.press("Tab");
    assert.equal(
      await p.evaluate(() => document.activeElement.dataset.explore),
      "ORPHA:171901",
    );
    await p.keyboard.press("Enter");
    await p
      .getByRole("heading", {
        name: "Primary cutaneous T-cell lymphoma",
        exact: true,
      })
      .waitFor();
    await p.getByRole("button", { name: "上一视角" }).click();
    await p.getByRole("heading", { name: names[0], exact: true }).waitFor();
    await delay(650);
    assert.deepEqual(errors, []);
    console.log(JSON.stringify(metrics));
  } finally {
    await ctx.request.delete(base + "/v1/cases/" + id, {
      headers: auth,
      data: { confirm_case_id: id },
    });
    await ctx.close();
    await browser.close();
  }
  fs.mkdirSync(out, { recursive: true });
  fs.copyFileSync(videoPath, out + "/xinfu-graph-walkthrough.webm");
  fs.writeFileSync(
    out + "/measurements.json",
    JSON.stringify(metrics, null, 2),
  );
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
