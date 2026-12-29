import { Application, Graphics } from "pixi.js";
import "pixi.js/unsafe-eval";
import {
  forceSimulation,
  forceLink,
  forceManyBody,
  forceCollide,
  forceX,
  forceY,
} from "d3-force";
import { createDragMotion } from "./dragMotion";
import { COLORS, DEFAULTS, KIND, RELATION, radius } from "./terms";

const NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs) {
  const el = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs))
    el.setAttribute(key, String(value));
  return el;
}
const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
const cssColor = (n) => "#" + n.toString(16).padStart(6, "0");
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const cache = new Map();
function remember(key, value) {
  cache.delete(key);
  cache.set(key, value);
  if (cache.size > 32) cache.delete(cache.keys().next().value);
}
function curve(edge, points) {
  const a = points.get(edge.subject),
    b = points.get(edge.object);
  const dx = b.x - a.x,
    dy = b.y - a.y,
    len = Math.hypot(dx, dy) || 1;
  const bend = edge.bend;
  const c = {
    x: (a.x + b.x) / 2 - (dy / len) * bend,
    y: (a.y + b.y) / 2 + (dx / len) * bend,
  };
  return { a, b, c };
}

export async function createScene(host, callbacks) {
  const app = new Application();
  const options = {
    autoStart: false,
    sharedTicker: false,
    antialias: true,
    backgroundAlpha: 0,
    resolution: Math.min(devicePixelRatio || 1, 2),
    autoDensity: true,
    preference: ["webgl", "canvas"],
  };
  await app.init(options);
  app.stop();
  const ink = new Graphics();
  app.stage.addChild(ink);
  const overlay = svg("svg", {
    "aria-label": "有向知识图谱",
    role: "group",
    class: "atlas-hit-layer",
  });
  const edgeLayer = svg("g", {}),
    nodeLayer = svg("g", {});
  overlay.append(edgeLayer, nodeLayer);
  const tooltip = document.createElement("div");
  tooltip.className = "atlas-tip";
  tooltip.hidden = true;
  host.append(app.canvas, overlay, tooltip);
  const events = new AbortController(),
    listen = (el, name, fn, opts = {}) =>
      el.addEventListener(name, fn, { ...opts, signal: events.signal });
  const motions = new Set();
  let paired = false;
  const measure = document.createElement("canvas").getContext("2d");
  measure.font = "500 15px Arial, sans-serif";
  let width = 1,
    height = 1,
    frame = 0,
    disposed = false,
    hot = false,
    drag = null,
    motionTime = 0,
    tween = null,
    hover = null,
    scope = "",
    center = "";
  let points = new Map(),
    links = [],
    adj = new Map(),
    graph = null,
    theme = "light",
    settings = { ...DEFAULTS },
    selection = {},
    camera = { x: 0, y: 0, zoom: 1 };
  let sim = forceSimulation().stop(),
    origin = { x: 0, y: 0 };
  function renderSoon() {
    if (!disposed && !frame) frame = requestAnimationFrame(draw);
  }
  function save() {
    if (!scope) return;
    remember(scope, {
      positions: new Map(
        [...points].map(([id, n]) => [
          id,
          { x: n.x, y: n.y, pinned: n.pinned },
        ]),
      ),
      camera: { ...camera },
    });
  }
  function commit() {
    save();
    callbacks().onView({ ...camera });
  }
  function applyForces() {
    sim
      .force("charge", forceManyBody().strength(-settings.charge))
      .force(
        "links",
        forceLink(links.map((e) => ({ source: e.subject, target: e.object })))
          .id((n) => n.id)
          .distance(settings.distance)
          .strength(0.28),
      )
      .force(
        "collision",
        forceCollide((n) => radius(n.degree) + 16),
      )
      .force("x", forceX(origin.x).strength(settings.gravity / 100))
      .force("y", forceY(origin.y).strength(settings.gravity / 100));
  }
  function fitCamera() {
    if (!points.size) return { x: 0, y: 0, zoom: 1 };
    const ns = [...points.values()],
      xs = ns.map((n) => n.x),
      ys = ns.map((n) => n.y);
    const l = Math.min(...xs),
      r = Math.max(...xs),
      t = Math.min(...ys),
      b = Math.max(...ys);
    if (paired) {
      const zoom = clamp((width * 0.5) / Math.max(1, r - l), 0.35, 3);
      return { x: (l + r) / 2, y: (t + b) / 2 + 17 / zoom, zoom };
    }
    return {
      x: (l + r) / 2,
      y: (t + b) / 2,
      zoom: clamp(
        Math.min(
          (width - 70) / Math.max(1, r - l),
          (height - 65) / Math.max(1, b - t),
        ),
        0.32,
        1.7,
      ),
    };
  }
  function fly(to, animate = true) {
    overlay.dataset.settled = "false";
    tween =
      animate && !reduced()
        ? { from: { ...camera }, to, time: performance.now() }
        : null;
    if (!tween) camera = { ...to };
    renderSoon();
  }
  function finishDrag() {
    for (const motion of motions) motion.finish();
    if (motions.size || drag?.moved) save();
    motions.clear();
    if (drag && overlay.hasPointerCapture(drag.id))
      overlay.releasePointerCapture(drag.id);
    drag = null;
  }
  function setGraph(next, key, restore) {
    if (!next) return;
    finishDrag();
    overlay.dataset.settled = "false";
    const same = scope === key,
      old = points,
      prior = scope ? { ...camera } : null;
    if (!same) save();
    const saved = cache.get(key);
    scope = key;
    const wasPair = paired;
    paired = next.nodes.length === 2 && next.edges.length === 1;
    graph = next;
    center = next.center?.id || "";
    hover = null;
    tooltip.hidden = true;
    tween = null;
    const pairs = new Map(),
      connections = new Map(next.nodes.map((n) => [n.id, new Set()]));
    links = next.edges.map((e) => ({ ...e }));
    for (const e of links) {
      connections.get(e.subject)?.add(e.object);
      connections.get(e.object)?.add(e.subject);
      const key = [e.subject, e.object].sort().join("|");
      if (!pairs.has(key)) pairs.set(key, []);
      pairs.get(key).push(e);
    }
    adj = connections;
    for (const pair of pairs.values()) {
      pair.sort((a, b) => a.id.localeCompare(b.id));
      pair.forEach((e, i) => {
        e.bend =
          (i - (pair.length - 1) / 2) * 26 * (e.subject <= e.object ? 1 : -1);
      });
    }
    const pivot = old.get(center) ||
      saved?.positions.get(center) ||
      old.get(next.origin_group) ||
      prior || { x: 0, y: 0 };
    origin = { x: pivot.x, y: pivot.y };
    const fresh = new Map();
    for (const [i, item] of next.nodes.entries()) {
      const prev =
        (same ? old.get(item.id) : null) ||
        saved?.positions.get(item.id) ||
        old.get(item.id);
      const parent =
        [...adj.get(item.id)]
          .map((id) => fresh.get(id) || old.get(id))
          .find(Boolean) || origin;
      const theta = i * 2.39996;
      const dist = item.id === center ? 0 : same ? 26 : 74 + Math.sqrt(i) * 12;
      const n = {
        ...item,
        x: prev?.x ?? parent.x + Math.cos(theta) * dist,
        y: prev?.y ?? parent.y + Math.sin(theta) * dist,
        pinned: prev?.pinned || false,
      };
      // Held nodes keep their spatial context as a relation batch opens.
      if (
        n.id === center ||
        n.pinned ||
        (same && prev) ||
        saved?.positions.has(item.id)
      ) {
        n.fx = n.x;
        n.fy = n.y;
      }
      if (paired) {
        const stored = saved?.positions.get(n.id);
        n.fx = n.x =
          stored && (!same || wasPair) ? stored.x : i === 0 ? -100 : 100;
        n.fy = n.y = stored && (!same || wasPair) ? stored.y : 0;
      }
      fresh.set(n.id, n);
    }
    points = fresh;
    for (const e of links)
      if (e.subject === center || e.object === center) {
        const other = points.get(e.subject === center ? e.object : e.subject);
        other.prominence = Math.max(other.prominence || 0, e.priority || 0);
      }
    edgeLayer.replaceChildren();
    nodeLayer.replaceChildren();
    for (const e of links) {
      e.hit = svg("path", {
        class: "atlas-edge",
        "data-edge": e.id,
        tabindex: 0,
        role: "button",
        "aria-label": edgeTitle(e),
        fill: "none",
        stroke: "transparent",
        "stroke-width": 11,
      });
      edgeLayer.append(e.hit);
      if (paired) {
        e.label = svg("text", {
          class: "pair-relation",
          "text-anchor": "middle",
          "dominant-baseline": "middle",
          "data-edge": e.id,
        });
        e.label.textContent = RELATION[e.relation] || e.relation;
        e.gap = svg("rect", {
          class: "pair-gap",
          height: 22,
          rx: 4,
          "pointer-events": "none",
        });
        e.gapWidth = measure.measureText(e.label.textContent).width + 14;
        e.gap.setAttribute("width", e.gapWidth);
        edgeLayer.append(e.gap, e.label);
      }
    }
    for (const n of points.values()) {
      n.hit = svg("g", {
        "data-node": n.id,
        class: "atlas-node",
        tabindex: 0,
        role: "button",
        "aria-label": n.name + " · " + (KIND[n.kind] || n.kind),
      });
      n.hit.append(
        svg("circle", {
          r: Math.max(11, radius(n.degree) + 3),
          fill: "transparent",
        }),
      );
      n.label = svg("text", {
        class: "atlas-label",
        "pointer-events": paired ? "visiblePainted" : "none",
        "text-anchor": "middle",
      });
      n.label.textContent =
        n.name.length > 24 ? n.name.slice(0, 23) + "…" : n.name;
      n.hit.append(n.label);
      const more = svg("g", {
        class: "atlas-expand",
        role: "button",
        tabindex: 0,
        "aria-label": "展开" + n.name,
        "data-explore": n.id,
        transform: "translate(21 -5)",
      });
      more.append(
        svg("circle", { r: 9 }),
        svg("path", { d: "M-4 0H4 M0 -4V4", fill: "none" }),
      );
      n.hit.append(more);
      nodeLayer.append(n.hit);
    }
    sim.stop().nodes([...points.values()]);
    applyForces();
    sim.alpha(same ? 0.27 : 0.9).alphaDecay(0.065);
    if (!same && !saved) sim.tick(75);
    if (reduced()) sim.tick(120);
    hot = !reduced() && [...points.values()].some((n) => n.fx == null);
    if (!same || wasPair !== paired) {
      const fitted = fitCamera();
      const focus = !paired && next.mode === "local" && points.get(center);
      const target =
        (!same && (!paired || saved) ? restore : null) ||
        (!same ? saved?.camera : null) ||
        (focus ? { ...fitted, x: focus.x, y: focus.y } : fitted);
      if (prior) camera = prior;
      else camera = { ...target, zoom: target.zoom * 0.85 };
      fly(target);
    }
    overlay.dataset.renderer = app.renderer.name;
    overlay.dataset.nodes = points.size;
    overlay.dataset.edges = links.length;
    overlay.dataset.scope = key;
    renderSoon();
  }
  function edgeTitle(e) {
    return [
      graph.nodes.find((n) => n.id === e.subject)?.name,
      RELATION[e.relation] || e.relation,
      graph.nodes.find((n) => n.id === e.object)?.name,
    ].join(e.undirected ? " · " : " → ");
  }
  function draw(now) {
    frame = 0;
    if (disposed) return;
    if (motions.size) {
      const seconds = Math.min(0.05, (now - motionTime) / 1000);
      motionTime = now;
      for (const motion of motions) {
        motion.tick(seconds, camera.zoom);
        if (!motion.moving) motions.delete(motion);
      }
      if (!motions.size) save();
    }
    if (hot) {
      sim.tick();
      if (sim.alpha() < 0.008) {
        hot = false;
        save();
      }
    }
    if (tween) {
      const t = clamp((now - tween.time) / 380, 0, 1),
        s = t * t * (3 - 2 * t);
      for (const k of ["x", "y", "zoom"])
        camera[k] = tween.from[k] + (tween.to[k] - tween.from[k]) * s;
      if (t === 1) tween = null;
    }
    const pal = COLORS[theme],
      z = camera.zoom;
    const explicit = links.find((e) => e.id === selection.edge);
    const active = explicit || (paired && selection.node ? links[0] : null);
    const picked = new Set(
      [selection.node, explicit?.subject, explicit?.object].filter(Boolean),
    );
    const hovered = hover?.node,
      he = links.find((e) => e.id === hover?.edge);
    const near = hovered
      ? new Set([hovered, ...(adj.get(hovered) || [])])
      : he
        ? new Set([he.subject, he.object])
        : null;
    const screen = new Map();
    for (const n of points.values())
      screen.set(n.id, {
        x: width / 2 + (n.x - camera.x) * z,
        y: height / 2 + (n.y - camera.y) * z,
      });
    ink.clear();
    for (const e of links) {
      const { a, b, c } = curve(e, screen),
        selected = e.id === active?.id,
        lit =
          selected ||
          e.id === he?.id ||
          (hovered && (e.subject === hovered || e.object === hovered));
      const color = lit ? pal.active : pal.line,
        alpha = lit ? 1 : near || active ? 0.16 : 0.82;
      ink
        .moveTo(a.x, a.y)
        .quadraticCurveTo(c.x, c.y, b.x, b.y)
        .stroke({ color, alpha, width: lit ? 1.65 : 0.9 });
      e.hit.setAttribute("d", `M${a.x},${a.y} Q${c.x},${c.y} ${b.x},${b.y}`);
      e.hit.dataset.lit = lit ? "true" : "false";
      if (e.label) {
        e.gap.setAttribute("x", (a.x + b.x - e.gapWidth) / 2);
        e.gap.setAttribute("y", (a.y + b.y) / 2 - 11);
        e.label.setAttribute("x", (a.x + b.x) / 2);
        e.label.setAttribute("y", (a.y + b.y) / 2);
        e.label.dataset.active = lit;
      }
      if (lit && graph.mode === "local" && !e.undirected) {
        const angle = Math.atan2(b.y - c.y, b.x - c.x),
          r =
            (paired
              ? e.object === center
                ? 7
                : 5.5
              : radius(points.get(e.object).degree)) + 4;
        const x = b.x - r * Math.cos(angle),
          y = b.y - r * Math.sin(angle);
        ink
          .moveTo(x, y)
          .lineTo(
            x - 8 * Math.cos(angle - 0.43),
            y - 8 * Math.sin(angle - 0.43),
          )
          .lineTo(
            x - 8 * Math.cos(angle + 0.43),
            y - 8 * Math.sin(angle + 0.43),
          )
          .closePath()
          .fill({ color });
      }
    }
    const order = [...points.values()].sort(
      (a, b) =>
        priority(b) - priority(a) ||
        (b.prominence || 0) - (a.prominence || 0) ||
        (b.degree || 0) - (a.degree || 0),
    );
    const boxes = [];
    function priority(n) {
      return picked.has(n.id)
        ? 4
        : n.id === center
          ? 3
          : n.id === hovered
            ? 2
            : n.kind === "group"
              ? 1
              : 0;
    }
    for (const [i, n] of order.entries()) {
      const { x, y } = screen.get(n.id),
        p = priority(n),
        color = pal[n.kind] || pal.group,
        r = paired
          ? n.id === center
            ? 7
            : 5.5
          : radius(n.degree) + (n.id === center ? 1 : 0),
        dim =
          (near
            ? !near.has(n.id)
            : !!active && ![active.subject, active.object].includes(n.id)) &&
          !picked.has(n.id);
      ink.circle(x, y, r).fill({ color, alpha: dim ? 0.23 : 0.98 });
      if (p === 4 || p === 2)
        ink.circle(x, y, r + 3.1).stroke({
          color: p === 4 || p === 2 ? pal.active : color,
          width: p === 4 ? 1.5 : 1.15,
          alpha: dim ? 0.4 : 1,
        });
      const status = selection.observed?.[n.id]?.status;
      if (status) {
        const mark = { present: 0x198356, absent: 0xc65b5b, pending: 0xb98d24 }[
          status
        ];
        ink
          .circle(x + r, y - r, 3.8)
          .fill(mark)
          .stroke({ color: pal.bg, width: 1 });
      }
      if (selection.candidate === n.id)
        ink
          .circle(x - r, y - r, 3.8)
          .fill(0x4483c3)
          .stroke({ color: pal.bg, width: 1 });
      n.hit.setAttribute("transform", `translate(${x} ${y})`);
      n.hit.dataset.status = status || "";
      n.hit.dataset.lit = near?.has(n.id) ? "true" : "false";
      n.hit.dataset.selected = picked.has(n.id) ? "true" : "false";
      if (paired) {
        const labelWidth = Math.min(240, width * 0.43);
        if (n.wrapWidth !== labelWidth) {
          const tokens =
            n.name.match(/[A-Za-z0-9][A-Za-z0-9’'/-]*|[^\s]/gu) || [];
          let lines = [],
            line = "";
          for (const token of tokens) {
            const next =
              line +
              (/[A-Za-z0-9]$/.test(line) && /^[A-Za-z0-9]/.test(token)
                ? " "
                : "") +
              token;
            if (line && measure.measureText(next).width > labelWidth) {
              lines.push(line);
              line = token;
            } else line = next;
          }
          if (line) lines.push(line);
          n.label.replaceChildren(
            ...lines.map((txt, i) => {
              const span = svg("tspan", { x: 0, dy: i ? 19 : 0 });
              span.textContent = txt + (i < lines.length - 1 ? " " : "");
              return span;
            }),
          );
          n.wrapWidth = labelWidth;
        }
        n.label.setAttribute("visibility", "visible");
        n.label.setAttribute("x", 0);
        n.label.setAttribute("y", r + 24);
        n.label.setAttribute("fill", cssColor(pal.ink));
        boxes.push([]);
        continue;
      }
      const allow =
        (p > 0 && (p !== 2 || z >= 0.79)) ||
        (z >= 0.79 &&
          i <
            Math.ceil(
              ((points.size * settings.density) / 100) *
                clamp((z - 0.68) * 1.2, 0.18, 2.5),
            ));
      let pos = null;
      if (allow && x > -10 && x < width + 10 && y > -10 && y < height + 10) {
        const w =
          n.labelWidth ??
          (n.labelWidth = Math.max(
            18,
            [...n.label.textContent].reduce(
              (s, ch) => s + (ch.charCodeAt(0) > 255 ? 12 : 6.9),
              0,
            ),
          ));
        for (const [ox, oy] of [
          [0, r + 15],
          [0, -r - 6],
          [r + w / 2 + 5, 4],
          [-r - w / 2 - 5, 4],
        ]) {
          const box = [
            x + ox - w / 2 - 2,
            y + oy - 12,
            x + ox + w / 2 + 2,
            y + oy + 3,
          ];
          if (box[0] < 2 || box[2] > width - 2 || box[1] < 0 || box[3] > height)
            continue;
          if (
            boxes.every(
              (a) =>
                a[2] < box[0] ||
                a[0] > box[2] ||
                a[3] < box[1] ||
                a[1] > box[3],
            )
          ) {
            pos = [ox, oy];
            boxes.push(box);
            break;
          }
        }
      }
      n.label.setAttribute("visibility", pos ? "visible" : "hidden");
      if (pos) {
        n.label.setAttribute("x", pos[0]);
        n.label.setAttribute("y", pos[1]);
        n.label.setAttribute("fill", cssColor(pal.ink));
        n.label.style.opacity = dim ? ".32" : "1";
      }
    }
    overlay.dataset.zoom = z.toFixed(3);
    overlay.dataset.labels = boxes.length;
    overlay.dataset.settled = String(!hot && !tween && !motions.size);
    app.render();
    if (hot || tween || motions.size) renderSoon();
  }
  function hit(target) {
    const expand = target.closest?.("[data-explore]");
    if (expand) return { node: expand.dataset.explore, expand: true };
    const el = target.closest?.("[data-node],[data-edge]");
    return el?.dataset.node
      ? { node: el.dataset.node }
      : el?.dataset.edge
        ? { edge: el.dataset.edge }
        : null;
  }
  function setHover(h, event) {
    hover = h;
    tooltip.hidden = !h;
    if (h) {
      const e = h.edge && links.find((edge) => edge.id === h.edge);
      const n = h.node && points.get(h.node);
      tooltip.textContent = e
        ? edgeTitle(e)
        : [
            n.name,
            n.id,
            selection.observed?.[n.id]?.status &&
              { present: "已确认有", absent: "明确无", pending: "待核对" }[
                selection.observed[n.id].status
              ],
            selection.candidate === n.id ? "图像候选" : "",
          ]
            .filter(Boolean)
            .join(" · ");
      const rect = host.getBoundingClientRect();
      tooltip.style.left =
        clamp(
          (event?.clientX ?? rect.left + 8) - rect.left + 10,
          4,
          Math.max(4, width - tooltip.offsetWidth - 5),
        ) + "px";
      tooltip.style.top =
        clamp(
          (event?.clientY ?? rect.top + 8) - rect.top + 16,
          4,
          height - tooltip.offsetHeight - 6,
        ) + "px";
    }
    renderSoon();
  }
  const local = (e) => {
    const b = host.getBoundingClientRect();
    return { x: e.clientX - b.left, y: e.clientY - b.top };
  };
  function zoom(factor, p = { x: width / 2, y: height / 2 }) {
    tween = null;
    const z = clamp(camera.zoom * factor, 0.25, 5);
    camera.x += (p.x - width / 2) * (1 / camera.zoom - 1 / z);
    camera.y += (p.y - height / 2) * (1 / camera.zoom - 1 / z);
    camera.zoom = z;
    renderSoon();
    commit();
  }
  listen(
    overlay,
    "wheel",
    (e) => {
      e.preventDefault();
      zoom(Math.exp(-clamp(e.deltaY, -200, 200) * 0.0022), local(e));
    },
    { passive: false },
  );
  listen(overlay, "pointerdown", (e) => {
    if (e.button !== 0 || drag) return;
    const p = local(e);
    drag = {
      ...p,
      start: p,
      target: hit(e.target),
      id: e.pointerId,
      moved: false,
    };
    overlay.setPointerCapture(e.pointerId);
    tween = null;
  });
  listen(overlay, "pointermove", (e) => {
    if (!drag) {
      setHover(hit(e.target), e);
      return;
    }
    if (e.pointerId !== drag.id) return;
    const p = local(e);
    if (!drag.moved && Math.hypot(p.x - drag.start.x, p.y - drag.start.y) < 4)
      return;
    hover = null;
    tooltip.hidden = true;
    const dx = (p.x - drag.x) / camera.zoom,
      dy = (p.y - drag.y) / camera.zoom,
      n = points.get(drag.target?.node);
    if (n) {
      if (!drag.moved) {
        hot = false;
        const previous = [...motions].find((m) => m.particles.has(n.id));
        if (previous) motions.delete(previous);
        drag.motion = createDragMotion(n, points, adj, reduced(), previous);
      }
      if (!motions.size) motionTime = performance.now();
      drag.motion.moveBy(dx, dy, camera.zoom);
      if (drag.motion.moving) motions.add(drag.motion);
      overlay.dataset.settled = String(!motions.size);
    } else {
      camera.x -= dx;
      camera.y -= dy;
    }
    drag.moved = true;
    Object.assign(drag, p);
    renderSoon();
  });
  let lastClick = null;
  function select(h) {
    if (h?.expand) callbacks().onExplore(h.node);
    else if (h?.edge) callbacks().onEdge(h.edge);
    else if (h?.node) callbacks().onNode(h.node);
  }
  listen(overlay, "pointerup", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const s = drag;
    drag = null;
    overlay.releasePointerCapture(e.pointerId);
    if (s.moved) {
      commit();
      lastClick = null;
      return;
    }
    if (
      s.target?.node &&
      lastClick?.id === s.target.node &&
      performance.now() - lastClick.time < 340
    ) {
      callbacks().onExplore(s.target.node);
      lastClick = null;
    } else {
      select(s.target);
      lastClick = { id: s.target?.node, time: performance.now() };
    }
  });
  listen(overlay, "pointercancel", (e) => {
    if (drag?.id !== e.pointerId) return;
    if (drag.moved) commit();
    drag = null;
    setHover(null);
  });
  listen(overlay, "pointerleave", () => {
    if (!drag) setHover(null);
  });
  listen(overlay, "focusin", (e) => setHover(hit(e.target)));
  listen(overlay, "focusout", () => setHover(null));
  listen(overlay, "keydown", (e) => {
    if (["Enter", " "].includes(e.key)) {
      e.preventDefault();
      select(hit(e.target));
    }
  });
  function resize() {
    width = Math.max(1, host.clientWidth);
    height = Math.max(1, host.clientHeight);
    app.renderer.resize(width, height);
    if (paired && !drag) {
      tween = null;
      camera = fitCamera();
    }
    renderSoon();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  resize();
  return {
    setGraph,
    zoom,
    fit() {
      const target = fitCamera();
      fly(target);
      callbacks().onView(target);
    },
    setStyle(next, colors) {
      selection = next;
      theme = colors;
      renderSoon();
    },
    configure(next) {
      const physics = ["charge", "distance", "gravity"].some(
        (k) => settings[k] !== next[k],
      );
      settings = next;
      if (physics && points.size && !paired) {
        finishDrag();
        for (const n of points.values())
          if (!n.pinned) {
            n.fx = null;
            n.fy = null;
          }
        applyForces();
        sim.alpha(0.5);
        if (reduced()) sim.tick(100);
        else hot = true;
      }
      renderSoon();
    },
    destroy() {
      disposed = true;
      finishDrag();
      save();
      events.abort();
      observer.disconnect();
      cancelAnimationFrame(frame);
      sim.stop();
      overlay.remove();
      tooltip.remove();
      app.destroy(true, { children: true });
    },
  };
}
