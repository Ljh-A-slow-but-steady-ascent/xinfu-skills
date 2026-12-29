import test from "node:test";
import assert from "node:assert/strict";
import { sampleProgress, smoothEpochPath, summarizeValidation } from "./trainingReplay.js";

test("smooth chart passes through the exact logged points without carrying a slope through a turning point", () => {
  assert.equal(smoothEpochPath([[0, 0], [3, 6], [6, 0]]),
    "M0.00,0.00C1.00,2.00 2.00,6.00 3.00,6.00C4.00,6.00 5.00,2.00 6.00,0.00");
});

test("a corrected sample stays in the cumulative count and can still be wrong in a later frame", () => {
  const samples = [{img_id: "a.png", label: "BCC"}, {img_id: "b.png", label: "NEV"}];
  const frames = [["MEL", "ACK"], ["BCC", "ACK"], ["MEL", "NEV"]].map((labels) => ({
    predictions: labels.map((label) => ({label})),
  }));
  const result = sampleProgress(samples, frames, 2);
  assert.equal(result.correct, 1);
  assert.equal(result.cumulative, 2);
  assert.equal(result.fixed, 1);
  assert.equal(result.regressed, 1);
  assert.equal(result.focus.img_id, "b.png");
});

test("accuracy, balanced accuracy and F1 use the same validation counts", () => {
  const result = summarizeValidation([[4, 1], [2, 3]]);
  assert.equal(result.total, 10);
  assert.equal(result.accuracy, 0.7);
  assert.equal(result.balancedAccuracy, 0.7);
  assert.deepEqual(result.f1, [8/11, 6/9]);
  assert.equal(result.macroF1, (8/11 + 6/9)/2);
  assert.equal(summarizeValidation([[0]]), null);
});
