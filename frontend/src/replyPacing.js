const TICK_MS = 50;
const BACKLOG_THRESHOLD = 60;
const segmenter = typeof Intl.Segmenter === "function" ? new Intl.Segmenter() : null;

function graphemes(text) {
  return segmenter ? Array.from(segmenter.segment(text), item => item.segment) : Array.from(text);
}

export function createReplyPacer(publish, signal) {
  let target = "";
  let units = [];
  let shown = 0;
  let timer;
  let complete;

  function stop() {
    clearTimeout(timer);
    timer = undefined;
    complete?.();
    complete = undefined;
  }

  function schedule() {
    if (timer !== undefined || shown >= units.length || signal.aborted) return;
    timer = setTimeout(() => {
      timer = undefined;
      // Use the same ceiling after a buffered network burst or a delayed timer.
      shown += units.length - shown > BACKLOG_THRESHOLD ? 2 : 1;
      publish(units.slice(0, shown).join(""));
      if (shown === units.length) stop();
      else schedule();
    }, TICK_MS);
  }

  function offer(text) {
    if (signal.aborted || text === target) return;
    target = text;
    const next = graphemes(text);
    let common = 0;
    while (common < shown && units[common] === next[common]) common++;
    units = next;
    if (common < shown) {
      shown = common;
      publish(units.slice(0, shown).join(""));
    }
    schedule();
  }

  signal.addEventListener("abort", stop, { once: true });
  return {
    offer,
    finish(text) {
      offer(text);
      if (signal.aborted || shown >= units.length) return Promise.resolve();
      return new Promise(resolve => { complete = resolve; });
    },
    dispose() {
      stop();
      signal.removeEventListener("abort", stop);
    },
  };
}
