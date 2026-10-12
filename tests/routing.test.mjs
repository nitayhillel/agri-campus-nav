// Run with: node --test tests/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildAdjacency, shortestPath, distanceToRoute } from '../lib/routing.js';
import { searchDestinations, normalize } from '../lib/search.js';

// tiny graph: 0-1-2 line, 0-3-2 detour that is longer
const graph = {
  nodes: [[31.9, 34.8], [31.9, 34.801], [31.9, 34.802], [31.901, 34.801]],
  edges: [[0, 1, 100], [1, 2, 100], [0, 3, 200], [3, 2, 200]],
};

test('shortest path picks the cheaper branch', () => {
  const r = shortestPath(buildAdjacency(graph), 0, 2);
  assert.deepEqual(r.path, [0, 1, 2]);
  assert.equal(r.meters, 200);
});

test('unreachable target returns null', () => {
  const g2 = { nodes: [...graph.nodes, [31.95, 34.9]], edges: graph.edges };
  assert.equal(shortestPath(buildAdjacency(g2), 0, 4), null);
});

// Walkable-ground shortcuts carry a 4th element: routing cost = metres * off-path
// penalty. The router minimises cost but must report true walking metres.
test('a short open-ground shortcut wins over a much longer walkway', () => {
  const g = {
    nodes: [[31.9, 34.8], [31.9005, 34.8005], [31.9, 34.801]],
    edges: [[0, 1, 80], [1, 2, 80], [0, 2, 100, 125]],
  };
  const r = shortestPath(buildAdjacency(g), 0, 2);
  assert.deepEqual(r.path, [0, 2]);
  assert.equal(r.meters, 100);
  assert.equal(r.cost, 125);
});

test('a small detour on a mapped walkway beats cutting across', () => {
  // walkway route costs 110 + 10 = 120; the 100 m shortcut costs 125 with the penalty
  const g = {
    nodes: [[31.9, 34.8], [31.9005, 34.8005], [31.9, 34.801]],
    edges: [[0, 1, 110], [1, 2, 10], [0, 2, 100, 125]],
  };
  const r = shortestPath(buildAdjacency(g), 0, 2);
  assert.deepEqual(r.path, [0, 1, 2]);
  assert.equal(r.meters, 120);
  assert.equal(r.cost, 120);
});

test('graphs without costs (OSM-only) still route on plain metres', () => {
  const r = shortestPath(buildAdjacency(graph), 0, 2);
  assert.equal(r.meters, 200);
  assert.equal(r.cost, 200);
});

test('distance to route is ~0 on the route and grows off it', () => {
  const on = distanceToRoute(graph, 31.9, 34.8005, [0, 1]);
  assert.ok(on < 1, `on-route distance ${on}`);
  const off = distanceToRoute(graph, 31.9005, 34.8005, [0, 1]);
  assert.ok(off > 40, `off-route distance ${off}`);
});

test('search: exact, prefix, Hebrew and room-number matching', () => {
  const dests = [
    { name_en: 'Lubell', name_he: 'לובל', rooms: ['5'] },
    { name_en: 'Kennedy-Leigh A', name_he: null, rooms: ['101', '110'] },
  ];
  assert.equal(searchDestinations(dests, 'lubell')[0].name_en, 'Lubell');
  assert.equal(searchDestinations(dests, 'לובל')[0].name_en, 'Lubell');
  assert.equal(searchDestinations(dests, '110')[0].name_en, 'Kennedy-Leigh A');
  assert.equal(searchDestinations(dests, 'kennedy')[0].name_en, 'Kennedy-Leigh A');
  assert.equal(normalize('Kennedy-Leigh'), 'kennedy leigh');
});
