// Shortest-path routing over the campus walkway graph (A*-free Dijkstra with a binary heap).
// Graph format (public/data/graph.json): { nodes: [[lat,lng],...], edges: [[a,b,meters],...] }
//
// Walkable-ground shortcuts carry a 4th element, a routing *cost* that is the
// real length times an off-path penalty (see scripts/build_walkable.py). The
// router minimises cost so a mapped walkway wins when the two options are
// comparable, while `meters` stays the true walking distance shown to the user.

export function buildAdjacency(graph) {
  const adj = Array.from({ length: graph.nodes.length }, () => []);
  for (const e of graph.edges) {
    const a = e[0], b = e[1], meters = e[2];
    const cost = e.length > 3 ? e[3] : meters;
    adj[a].push([b, cost, meters]);
    adj[b].push([a, cost, meters]);
  }
  return adj;
}

class MinHeap {
  constructor() { this.a = []; }
  push(item) {
    const a = this.a;
    a.push(item);
    let i = a.length - 1;
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (a[p][0] <= a[i][0]) break;
      [a[p], a[i]] = [a[i], a[p]];
      i = p;
    }
  }
  pop() {
    const a = this.a;
    const top = a[0];
    const last = a.pop();
    if (a.length) {
      a[0] = last;
      let i = 0;
      for (;;) {
        const l = 2 * i + 1, r = l + 1;
        let m = i;
        if (l < a.length && a[l][0] < a[m][0]) m = l;
        if (r < a.length && a[r][0] < a[m][0]) m = r;
        if (m === i) break;
        [a[m], a[i]] = [a[i], a[m]];
        i = m;
      }
    }
    return top;
  }
  get size() { return this.a.length; }
}

export function shortestPath(adj, src, dst) {
  if (src === dst) return { path: [src], meters: 0 };
  const dist = new Map([[src, 0]]);   // cost
  const prev = new Map();
  const walked = new Map([[src, 0]]); // true metres
  const heap = new MinHeap();
  heap.push([0, src]);
  while (heap.size) {
    const [d, u] = heap.pop();
    if (u === dst) break;
    if (d > (dist.get(u) ?? Infinity)) continue;
    for (const [v, w, m] of adj[u]) {
      const nd = d + w;
      if (nd < (dist.get(v) ?? Infinity)) {
        dist.set(v, nd);
        walked.set(v, (walked.get(u) ?? 0) + (m ?? w));
        prev.set(v, u);
        heap.push([nd, v]);
      }
    }
  }
  if (!dist.has(dst)) return null;
  const path = [dst];
  while (path[path.length - 1] !== src) path.push(prev.get(path[path.length - 1]));
  path.reverse();
  return { path, meters: walked.get(dst), cost: dist.get(dst) };
}

export function haversine(a, b) {
  const R = 6371000;
  const toRad = (x) => (x * Math.PI) / 180;
  const dLat = toRad(b[0] - a[0]);
  const dLng = toRad(b[1] - a[1]);
  const s = Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(a[0])) * Math.cos(toRad(b[0])) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(s));
}

export function nearestNode(graph, lat, lng) {
  let best = -1, bestD = Infinity;
  for (let i = 0; i < graph.nodes.length; i++) {
    const d = haversine([lat, lng], graph.nodes[i]);
    if (d < bestD) { bestD = d; best = i; }
  }
  return { node: best, meters: bestD };
}

// Distance (m) from a point to the polyline described by node indices.
export function distanceToRoute(graph, lat, lng, path) {
  let best = Infinity;
  for (let i = 0; i + 1 < path.length; i++) {
    const a = graph.nodes[path[i]], b = graph.nodes[path[i + 1]];
    best = Math.min(best, pointSegmentDistance([lat, lng], a, b));
  }
  if (path.length === 1) best = haversine([lat, lng], graph.nodes[path[0]]);
  return best;
}

// Equirectangular projection around the segment; accurate at campus scale.
function pointSegmentDistance(p, a, b) {
  const k = Math.cos((a[0] * Math.PI) / 180);
  const P = [p[1] * k, p[0]], A = [a[1] * k, a[0]], B = [b[1] * k, b[0]];
  const vx = B[0] - A[0], vy = B[1] - A[1];
  const len2 = vx * vx + vy * vy;
  let t = len2 === 0 ? 0 : ((P[0] - A[0]) * vx + (P[1] - A[1]) * vy) / len2;
  t = Math.max(0, Math.min(1, t));
  const cx = A[0] + t * vx, cy = A[1] + t * vy;
  const toM = 111320;
  return Math.hypot((P[0] - cx) * toM, (P[1] - cy) * toM);
}

export function pathLatLngs(graph, path) {
  return path.map((i) => graph.nodes[i]);
}
