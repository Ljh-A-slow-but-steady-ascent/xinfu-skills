import { useEffect, useId, useMemo, useState } from "react";
import { ImagePlus, LoaderCircle, Pause, Play, SkipBack } from "lucide-react";
import { request } from "./api";
import { sampleProgress, smoothEpochPath } from "./trainingReplay";

const PLOT = { width: 640, height: 260, left: 46, right: 46, top: 14, bottom: 31 };
const SERIES = [
  { key: "train_loss", name: "训练损失", tone: "train" },
  { key: "val_loss", name: "验证损失", tone: "val" },
  { key: "val_accuracy", name: "验证准确率", tone: "acc" },
];
const percent = (value) => `${(value * 100).toFixed(1)}%`;

function makeChart(points) {
  if (!points.length) return null;
  const start = points[0].epoch, end = points.at(-1).epoch;
  const { width, height, left, right, top, bottom } = PLOT;
  const loss = points.flatMap((point) => [point.train_loss, point.val_loss]).filter(Number.isFinite);
  const minLoss = Math.min(...loss) * 0.9;
  const maxLoss = Math.max(minLoss + 0.01, Math.max(...loss) * 1.08);
  const minAccuracy = Math.max(0, Math.min(...points.map((point) => point.val_accuracy)) - 0.12);
  const span = width - left - right;
  const lastX = width - right;
  const lastY = height - bottom;
  const x = (epoch) => left + (epoch - start) * span / Math.max(1, end - start);
  const y = (value, minimum, maximum) =>
    top + (1 - (value - minimum) / (maximum - minimum)) * (lastY - top);
  const yLoss = (value) => y(value, minLoss, maxLoss);
  const yAccuracy = (value) => y(value, minAccuracy, 1);
  const series = SERIES.map((entry) => {
    const scale = entry.key === "val_accuracy" ? yAccuracy : yLoss;
    const coordinates = points.flatMap((point) => Number.isFinite(point[entry.key])
      ? [[x(point.epoch), scale(point[entry.key])]] : []);
    return {...entry, scale, path: smoothEpochPath(coordinates)};
  });
  const interval = end - start <= 30 ? 5 : Math.ceil((end - start) / 30) * 5;
  const ticks = [start];
  for (let tick = Math.ceil((start + 2) / interval) * interval; tick <= end - 2; tick += interval) ticks.push(tick);
  if (end !== start) ticks.push(end);
  return { start, end, span, lastX, lastY, x, yLoss, minLoss, maxLoss, minAccuracy, series, ticks };
}

function CurveChart({ points, cursor, onSeek }) {
  const [hover, setHover] = useState(null);
  const clipId = useId();
  const chart = useMemo(() => makeChart(points), [points]);
  if (!chart) return null;
  const { width, height, left, top } = PLOT;
  const point = points[cursor];
  const inspected = hover == null ? point : points[Math.min(hover, cursor)];
  const currentX = chart.x(point.epoch);

  function locate(event) {
    const rect = event.currentTarget.getBoundingClientRect();
    const relative = ((event.clientX - rect.left) * width / rect.width - left) / chart.span;
    const epoch = chart.start + Math.max(0, Math.min(1, relative)) * (chart.end - chart.start);
    return points.findIndex((item) => item.epoch >= Math.round(epoch));
  }

  return <div className="curve-wrap replay-plot">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="训练损失、验证损失和验证准确率"
      onPointerMove={(event) => setHover(locate(event))} onPointerLeave={() => setHover(null)}
      onClick={(event) => onSeek(locate(event))}>
      <defs><clipPath id={clipId}><rect x={left - 2} y={0} width={currentX - left + 4} height={height}/></clipPath></defs>
      {[0, .25, .5, .75, 1].map((ratio) => {
        const loss = chart.minLoss + (chart.maxLoss - chart.minLoss) * ratio;
        const y = chart.yLoss(loss);
        const accuracy = chart.minAccuracy + (1 - chart.minAccuracy) * ratio;
        return <g key={ratio}>
          <line x1={left} x2={chart.lastX} y1={y} y2={y} className="curve-grid"/>
          <text x={left - 7} y={y + 4} textAnchor="end" className="curve-label">{loss.toFixed(1)}</text>
          <text x={chart.lastX + 7} y={y + 4} className="curve-label">{Math.round(accuracy * 100)}%</text>
        </g>;
      })}
      {chart.ticks.map((epoch) => <g key={epoch}>
        <line className="curve-grid replay-grid-x" x1={chart.x(epoch)} x2={chart.x(epoch)} y1={top} y2={chart.lastY}/>
        <text className="curve-label" x={chart.x(epoch)} y={height - 10} textAnchor="middle">{epoch}</text>
      </g>)}
      <g clipPath={`url(#${clipId})`}>
        {chart.series.map((series) => <path key={series.key} d={series.path} className={`curve-line curve-${series.tone}`}/>)}
      </g>
      <line className="curve-cursor replay-playhead" x1={currentX} x2={currentX} y1={top} y2={chart.lastY} />
      {hover != null && inspected !== point && <line className="curve-cursor" x1={chart.x(inspected.epoch)} x2={chart.x(inspected.epoch)} y1={top} y2={chart.lastY}/>}
      {chart.series.map((series) => Number.isFinite(point[series.key]) && <circle key={series.key}
        cx={currentX} cy={series.scale(point[series.key])} r={4} className={`curve-dot curve-${series.tone}-dot`}/>)}
    </svg>
    <div className="curve-legend">
      {SERIES.map(({key, name, tone}) => <span key={key} className={`lg lg-${tone}`}>{name}</span>)}
    </div>
    <p className="replay-plot-reading"><span>第 {inspected.epoch} 轮</span><span>训练损失 {inspected.train_loss?.toFixed(3) ?? "—"}</span><span>验证损失 {inspected.val_loss.toFixed(3)}</span><span>准确率 {percent(inspected.val_accuracy)}</span></p>
  </div>;
}

export function useReplayThumbnails(samples, token) {
  const ids = (samples || []).map((item) => item.img_id).join(",");
  const [images, setImages] = useState({});
  useEffect(() => {
    if (!ids) return;
    const queue = ids.split(",");
    const controller = new AbortController();
    const urls = [];
    setImages({});
    async function load() {
      while (queue.length && !controller.signal.aborted) {
        const id = queue.shift();
        try {
          const response = await request(`/v1/observatory/pad/image/${encodeURIComponent(id)}?thumbnail=true`,
            {signal: controller.signal}, token);
          const image = await response.blob();
          if (controller.signal.aborted) return;
          const url = URL.createObjectURL(image);
          urls.push(url);
          setImages((current) => ({...current, [id]: url}));
        } catch {
          if (!controller.signal.aborted) setImages((current) => ({...current, [id]: false}));
        }
      }
    }
    for (let worker = 0; worker < 4; worker += 1) void load();
    return () => {
      controller.abort();
      urls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [ids, token]);
  return images;
}

function SampleImage({ source, alt }) {
  return source ? <img src={source} alt={alt} /> : <span className="replay-photo-state" aria-label={source === false ? "图片暂不可用" : "正在加载图像"}>
    {source === false ? <ImagePlus size={17}/> : <LoaderCircle size={16} className="spin"/>}
  </span>;
}

function TrainingSamples({ samples, points, cursor, names, images, playing }) {
  const [picked, setPicked] = useState(null);
  const { items, focus: following, correct, cumulative, fixed, regressed } = sampleProgress(samples, points, cursor);
  const focus = items.find((item) => item.img_id === picked) || following;
  const label = (name) => names[name] || name;
  const alt = (item) => `标注 ${label(item.label)}，本轮预测 ${label(item.prediction.label)}`;

  return <div className="stage-right replay-samples">
    <div className="knowledge-sample-heading replay-stage-heading">
      <h3>样本回放</h3><span>第 {points[cursor].epoch} 轮</span>
    </div>
    <div className={`sample-stream stage-stream ${playing ? "live" : ""}`}>
      <div className="stream-thumb"><SampleImage key={focus.img_id} source={images[focus.img_id]} alt={alt(focus)}/></div>
      <div className="stream-info">
        <div className="replay-sample-label">
          <strong>{label(focus.label)}</strong>
          <span className={focus.correct ? "badge-ok" : "badge-bad"}>{focus.correct ? "预测正确" : `预测为 ${label(focus.prediction.label)}`}</span>
        </div>
        <small>{focus.prior && `上轮 ${label(focus.prior.label)} · `}本轮得分 {percent(focus.prediction.score)}</small>
        {focus.prompt && <p title={focus.prompt}>{focus.prompt}</p>}
        <div className="stream-counters">
          <div className="sc sc-ok" title="截至本轮至少判对一次的样本数">
            <strong data-replay-count="cumulative">{cumulative}<span> / {items.length}</span></strong><small>累计判对</small>
          </div>
          <div className="sc"><strong data-replay-count="correct">{correct}</strong><small>本轮判对</small></div>
          <div className="sc sc-bad"><strong>{items.length - correct}</strong><small>本轮判错</small></div>
        </div>
      </div>
    </div>
    <div className="replay-wall-caption"><strong>固定验证样本 · {items.length} 张</strong></div>
    <div className="mastery-wall" aria-label="固定验证样本墙">{items.map((item) =>
      <button type="button" key={item.img_id}
        className={`wall-thumb ${item.correct ? "ok" : "pending"}${item.fixed ? " replay-fixed" : ""}`}
        aria-label={`${item.img_id}，${alt(item)}`} aria-pressed={item.img_id === focus.img_id}
        title={alt(item)} onClick={() => setPicked(item.img_id)}>
        <SampleImage source={images[item.img_id]} alt=""/>
      </button>
    )}</div>
    <div className="replay-wall-footer">
      <span>{cursor === 0 ? "训练开始前" : `较上轮纠正 ${fixed} 张 · 新增误判 ${regressed} 张`}</span>
      {picked && <button className="replay-follow" type="button" onClick={() => setPicked(null)}>跟随轮次变化</button>}
    </div>
  </div>;
}

export default function TrainingReplay({ points, cursor, onPosition, status, samples, images, labelNames }) {
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const end = points.length - 1;
  const point = points[cursor];
  const showSamples = Boolean(samples?.length && point?.predictions?.length);
  const lastEpoch = points.at(-1)?.epoch;
  const interval = (showSamples ? 360 : 450) / speed;

  useEffect(() => {
    if (!playing || cursor >= end) return;
    const timer = window.setTimeout(() => {
      onPosition(cursor + 1);
      if (cursor + 1 === end) setPlaying(false);
    }, interval);
    return () => window.clearTimeout(timer);
  }, [cursor, end, playing, interval, onPosition]);

  function seek(index) {
    if (index < 0 || index > end) return;
    setPlaying(false);
    onPosition(index);
  }

  function togglePlayback() {
    if (!playing && cursor === end) onPosition(0);
    setPlaying(!playing);
  }

  return <section className="kb-panel stage-panel training-replay" aria-labelledby="training-replay-title">
    <div className={showSamples ? "stage-grid" : undefined}>
      <div className="stage-curve">
        <div className="stage-head replay-stage-heading">
          <h3 id="training-replay-title">训练回放</h3>
          <button type="button" className="play-button" onClick={togglePlayback} disabled={end < 1}>
            {playing ? <Pause size={15}/> : <Play size={15}/>}
            {playing ? "暂停回放" : "回放训练"}
          </button>
        </div>
        {point ? <>
          <div className="replay-epoch">第 {point.epoch} / {lastEpoch} 轮</div>
          <CurveChart points={points} cursor={cursor} onSeek={seek}/>
          <div className="training-playback">
            <button type="button" className="training-reset" aria-label="回到首轮" title="回到首轮" onClick={() => seek(0)} disabled={cursor <= 0}><SkipBack size={15}/></button>
            <input type="range" aria-label="训练轮次" aria-valuetext={`第 ${point.epoch} 轮，共 ${lastEpoch} 轮`}
              min="0" max={end} value={cursor} disabled={end < 1} onChange={(event) => seek(Number(event.target.value))}/>
            <label>速度<select value={speed} onChange={(event) => setSpeed(Number(event.target.value))}>
              {[0.5, 1, 2, 4].map((rate) => <option key={rate} value={rate}>{rate} 倍</option>)}
            </select></label>
          </div>
        </> : <div className="curve-empty" role="status">{status}</div>}
      </div>
      {showSamples && <TrainingSamples samples={samples} points={points} cursor={cursor} names={labelNames} images={images} playing={playing}/>}
    </div>
  </section>;
}
