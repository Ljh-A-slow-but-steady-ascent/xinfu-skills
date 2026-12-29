// Traverse visible relations without changing their medical direction in the graph.
export function createDragMotion(
  leader,
  points,
  adjacency,
  reducedMotion,
  previous,
) {
  const members = [{ node: leader, depth: 0 }];
  const visited = new Set([leader.id]);
  for (const member of members) {
    for (const id of adjacency.get(member.node.id) || []) {
      if (visited.has(id) || !points.has(id)) continue;
      visited.add(id);
      members.push({ node: points.get(id), depth: member.depth + 1 });
    }
  }

  const startX = leader.x,
    startY = leader.y;
  // On a quick re-grab, keep the resting geometry and the existing momentum.
  const oldLeader = previous?.particles.get(leader.id);
  const particles = new Map();
  for (const { node, depth } of members) {
    const old = previous?.particles.get(node.id);
    particles.set(node.id, {
      node,
      x: old ? startX + (old.x - oldLeader.x) : node.x,
      y: old ? startY + (old.y - oldLeader.y) : node.y,
      vx: old?.vx ?? 0,
      vy: old?.vy ?? 0,
      frequency: depth ? 9 + 13 / depth : 0,
    });
  }
  const followers = [...particles.values()].slice(1);
  let dx = 0,
    dy = 0,
    moving = false;

  function place(node, x, y) {
    node.x = x;
    node.y = y;
    if (node.fx != null) node.fx = x;
    if (node.fy != null) node.fy = y;
    node.vx = node.vy = 0;
  }

  function finish() {
    for (const f of followers) {
      place(f.node, f.x + dx, f.y + dy);
      f.vx = f.vy = 0;
    }
    moving = false;
  }

  return {
    particles,
    finish,
    get moving() {
      return moving;
    },
    moveBy(x, y, zoom) {
      dx += x;
      dy += y;
      leader.pinned = true;
      leader.fx = startX + dx;
      leader.fy = startY + dy;
      place(leader, leader.fx, leader.fy);
      moving = followers.length > 0 && !reducedMotion;
      if (reducedMotion) {
        finish();
        return;
      }
      // Carry the component along on a fast sweep, leaving a bounded elastic lag.
      const maxLag = 32 / zoom;
      for (const f of followers) {
        const targetX = f.x + dx,
          targetY = f.y + dy;
        const lagX = f.node.x - targetX,
          lagY = f.node.y - targetY;
        const distance = Math.hypot(lagX, lagY);
        if (distance > maxLag) {
          const scale = maxLag / distance;
          place(f.node, targetX + lagX * scale, targetY + lagY * scale);
        }
      }
    },
    tick(seconds, zoom) {
      if (!moving || seconds <= 0) return;
      // Small substeps keep spring damping consistent on slower screens.
      const steps = Math.ceil(seconds * 120);
      const dt = seconds / steps;
      moving = false;
      for (const f of followers) {
        const targetX = f.x + dx,
          targetY = f.y + dy;
        const stiffness = f.frequency ** 2,
          damping = 1.18 * f.frequency;
        let { x, y } = f.node;
        for (let i = 0; i < steps; i++) {
          f.vx += ((targetX - x) * stiffness - damping * f.vx) * dt;
          f.vy += ((targetY - y) * stiffness - damping * f.vy) * dt;
          x += f.vx * dt;
          y += f.vy * dt;
        }
        if (
          Math.hypot(targetX - x, targetY - y) * zoom < 0.12 &&
          Math.hypot(f.vx, f.vy) * zoom < 1
        ) {
          x = targetX;
          y = targetY;
          f.vx = f.vy = 0;
        } else {
          moving = true;
        }
        place(f.node, x, y);
      }
    },
  };
}
