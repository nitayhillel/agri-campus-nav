// Guards on the shipped routing data (public/data/*.json), not just on the code.
// These are the behaviours users actually notice: a route that walks past the
// building it is heading for and comes back, or a destination with one way in.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { buildAdjacency, shortestPathVia, nearestNodes, haversine, pathLatLngs } from '../lib/routing.js';

const graph = JSON.parse(readFileSync(new URL('../public/data/graph.json', import.meta.url)));
const dests = JSON.parse(readFileSync(new URL('../public/data/destinations.json', import.meta.url)));
const adj = buildAdjacency(graph);
const get = (id) => dests.find((d) => d.id === id);

function plan(from, dest) {
  const sources = nearestNodes(graph, from[0], from[1], 30, 3);
  const targets = dest.nodes?.length ? dest.nodes : [[dest.node, 0]];
  const r = shortestPathVia(adj, sources, targets);
  const poly = [from, ...pathLatLngs(graph, r.path), [dest.lat, dest.lng]];
  const meters = poly.slice(1).reduce((s, p, i) => s + haversine(poly[i], p), 0);
  return { r, poly, meters };
}

test('every routable destination has at least one way in', () => {
  assert.ok(dests.length > 50, `${dests.length} destinations`);
  for (const d of dests) {
    assert.ok(d.node >= 0 && d.node < graph.nodes.length, `${d.id} node ${d.node}`);
    if (d.nodes) {
      assert.ok(d.nodes.length >= 1, `${d.id} has an empty nodes list`);
      for (const [n, leg] of d.nodes) {
        assert.ok(n >= 0 && n < graph.nodes.length, `${d.id} access node ${n}`);
        assert.ok(leg >= 0 && leg <= 60, `${d.id} leg ${leg}`);
      }
    }
  }
});

test('most destinations can be entered from more than one side', () => {
  const multi = dests.filter((d) => (d.nodes?.length ?? 0) > 1).length;
  assert.ok(multi / dests.length > 0.5, `only ${multi}/${dests.length} have several entrances`);
});

// The reported problem: Franklin Alper -> Kennedy-Leigh A room 8 walked 269 m
// north around the building and came back to the only node it could reach.
// Kennedy-Leigh A has a named door in the middle of its west side (facing Koret
// Plaza) and another in the middle of its east side (facing Brody Boulevard).
const doorOf = (label) => graph.nodes[graph.entrances.find(
  (e) => e.building === 'kennedy-leigh-a' && e.label === label).node];

test('Franklin Alper enters Kennedy-Leigh A through the west door', () => {
  const from = get('b-franklin-alper');
  const dest = get('r-kennedy-leigh-a-0');
  const { r, meters } = plan([from.lat, from.lng], dest);
  const end = graph.nodes[r.path[r.path.length - 1]];
  const dWest = haversine(end, doorOf('west'));
  const dEast = haversine(end, doorOf('east'));
  assert.ok(dWest < 1, `route ends ${dWest.toFixed(1)} m from the west door`);
  assert.ok(dEast > 20, `route ends ${dEast.toFixed(1)} m from the east door`);
  assert.ok(meters < 200, `route is ${meters.toFixed(0)} m (was 269 m before the fix)`);
});

test('a destination east of Kennedy-Leigh A enters through the east door', () => {
  const from = get('b-lubell');            // east of the building, across Brody Boulevard area
  const dest = get('b-kennedy-leigh-a');
  const { r } = plan([from.lat, from.lng], dest);
  const end = graph.nodes[r.path[r.path.length - 1]];
  assert.ok(haversine(end, doorOf('east')) < 1,
    `route ends ${haversine(end, doorOf('east')).toFixed(1)} m from the east door`);
});

test('every named entrance is a graph node linked into the network', () => {
  assert.ok(graph.entrances?.length, 'no entrances in the graph');
  const adj = buildAdjacency(graph);
  for (const e of graph.entrances) {
    assert.ok(graph.nodes[e.node], `${e.building}.${e.label} node ${e.node} missing`);
    assert.ok(adj[e.node].length > 0, `${e.building}.${e.label} is not linked to any walkway`);
    assert.ok(e.links > 0);
  }
});

test('buildings without named doors still route to many entrances', () => {
  const dest = get('b-lubell');
  assert.equal(dest.door_nodes, undefined);
  assert.ok((dest.nodes?.length ?? 0) > 1);
});

test('a hall inside another building routes to that building', () => {
  const hall = get('b-abrahams-auditorium');
  const host = get('b-franklin-alper');
  assert.equal(hall.lat, host.lat);
  assert.equal(hall.lng, host.lng);
  assert.equal(hall.name_en, 'Abrahams Auditorium');   // the name stays its own
  assert.deepEqual(hall.nodes, host.nodes);
});
