import test from "node:test";
import assert from "node:assert/strict";
import { createDragMotion } from "./graph/dragMotion.js";

function fixture() {
  const points = new Map(
    ["a", "b", "c", "isolated"].map((id, i) => [
      id,
      { id, x: i * 100, y: 0, fx: i * 100, fy: 0 },
    ]),
  );
  const adj = new Map([
    ["a", ["b"]],
    ["b", ["a", "c"]],
    ["c", ["b"]],
  ]);
  return { points, adj };
}

function settle(motion) {
  for (let i = 0; i < 240 && motion.moving; i++) motion.tick(1 / 120, 1);
  assert.equal(motion.moving, false);
}

test("fast drag bounds stretch, propagates over two hops, then restores every edge", () => {
  const { points, adj } = fixture();
  const motion = createDragMotion(points.get("a"), points, adj, false);
  motion.moveBy(0, 200, 2);
  assert.ok(200 - points.get("b").y <= 16);
  motion.tick(1 / 60, 2);
  assert.ok(points.get("b").y > points.get("c").y);
  let peak = 0;
  for (let i = 0; i < 120; i++) {
    motion.tick(1 / 120, 2);
    peak = Math.max(peak, points.get("b").y);
  }
  assert.ok(peak > 200, "the neighbor swings past its resting position");
  settle(motion);
  for (const id of ["a", "b", "c"]) assert.equal(points.get(id).fy, 200);
  assert.equal(points.get("isolated").y, 0);
});

test("grabbing a different moving node preserves the original resting shape", () => {
  const { points, adj } = fixture();
  const first = createDragMotion(points.get("a"), points, adj, false);
  first.moveBy(55, 50, 1);
  first.tick(1 / 60, 1);
  const second = createDragMotion(points.get("c"), points, adj, false, first);
  second.moveBy(-38, -14, 1);
  settle(second);
  for (const [left, right] of [
    ["a", "b"],
    ["b", "c"],
  ]) {
    assert.ok(Math.abs(points.get(right).x - points.get(left).x - 100) < 1e-9);
    assert.equal(points.get(right).y, points.get(left).y);
  }
});

test("reduced motion translates the component synchronously", () => {
  const { points, adj } = fixture();
  const motion = createDragMotion(points.get("c"), points, adj, true);
  motion.moveBy(30, 40, 1);
  assert.equal(points.get("a").x, 30);
  assert.equal(points.get("b").y, 40);
  assert.equal(points.get("isolated").y, 0);
  assert.equal(motion.moving, false);
});
