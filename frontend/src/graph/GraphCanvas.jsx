import React, { useEffect, useRef, useState } from "react";
import {
  Expand,
  Focus,
  Minus,
  Plus,
  SlidersHorizontal,
  SunMoon,
} from "lucide-react";
import { createScene } from "./scene";
import { DEFAULTS } from "./terms";

export default function GraphCanvas(props) {
  const host = useRef(),
    outer = useRef(),
    engine = useRef(),
    latest = useRef(props);
  const [ready, setReady] = useState(false),
    [error, setError] = useState("");
  const [settings, configure] = useState(DEFAULTS),
    [dark, setDark] = useState(false);
  latest.current = props;
  useEffect(() => {
    let live = true;
    createScene(host.current, () => latest.current)
      .then((scene) => {
        if (!live) {
          scene.destroy();
          return;
        }
        engine.current = scene;
        setReady(true);
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
      engine.current?.destroy();
      engine.current = null;
    };
  }, []);
  useEffect(() => {
    if (ready && props.graph)
      engine.current.setGraph(props.graph, props.scope, latest.current.view);
  }, [ready, props.graph, props.scope]);
  useEffect(() => {
    engine.current?.setStyle(
      {
        edge: props.edge,
        node: props.node,
        observed: props.observed,
        candidate: props.candidate,
      },
      dark ? "dark" : "light",
    );
  }, [
    ready,
    props.edge,
    props.node,
    props.observed,
    props.candidate,
    dark,
    props.graph,
  ]);
  useEffect(() => {
    engine.current?.configure(settings);
  }, [ready, settings]);
  return (
    <div
      className={
        "atlas-surface " +
        (dark ? "is-dark" : "is-light") +
        (props.graph?.nodes.length === 2 && props.graph.edges.length === 1
          ? " is-pair"
          : "")
      }
      ref={outer}
    >
      <div ref={host} className="atlas-stage" />
      {error && (
        <p className="kg-error" role="alert">
          {error}
        </p>
      )}
      <div className="atlas-actions">
        <button
          title="放大图谱"
          aria-label="放大图谱"
          onClick={() => engine.current?.zoom(1.3)}
        >
          <Plus />
        </button>
        <button
          title="缩小图谱"
          aria-label="缩小图谱"
          onClick={() => engine.current?.zoom(1 / 1.3)}
        >
          <Minus />
        </button>
        <button
          title="适应当前子图"
          aria-label="适应当前子图"
          onClick={() => engine.current?.fit()}
        >
          <Focus />
        </button>
        <button
          title="切换图谱明暗"
          aria-label="切换图谱明暗"
          aria-pressed={dark}
          onClick={() => setDark(!dark)}
        >
          <SunMoon />
        </button>
        {document.fullscreenEnabled && (
          <button
            title="全屏图谱"
            aria-label="全屏图谱"
            onClick={() =>
              document.fullscreenElement
                ? document.exitFullscreen()
                : outer.current.requestFullscreen()
            }
          >
            <Expand />
          </button>
        )}
      </div>
      <div className="atlas-canvas-foot">
        {props.children}
        <details className="atlas-settings">
          <summary>
            <SlidersHorizontal size={14} />
            布局设置
          </summary>
          {Object.entries({
            charge: ["斥力", 60, 600],
            distance: ["连线距离", 38, 180],
            gravity: ["向心力", 1, 18],
            density: ["标签密度", 10, 100],
          }).map(([key, [label, min, max]]) => (
            <label key={key}>
              {label}
              <input
                type="range"
                min={min}
                max={max}
                aria-label={label}
                value={settings[key]}
                onChange={(e) =>
                  configure({ ...settings, [key]: Number(e.target.value) })
                }
              />
              <output>{settings[key]}</output>
            </label>
          ))}
          <button onClick={() => configure({ ...DEFAULTS })}>恢复默认</button>
        </details>
      </div>
    </div>
  );
}
