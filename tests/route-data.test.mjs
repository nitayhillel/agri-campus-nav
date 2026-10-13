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

// The reported problem: Franklin Alper -> Kennedy-Leigh A room 8 walked north
// past the building and came back to the only node it could reach.
test('Franklin Alper to Kennedy-Leigh A room 8 does not loop around the building', () => {
  const from = get('b-franklin-alper');
  const dest = get('r-kennedy-leigh-a-0');
  const { poly, meters } = plan([from.lat, from.lng], dest);
  const northmost = Math.max(...poly.map((p) => p[0]));
  const overshootM = (northmost - dest.lat) * 111320;
  assert.ok(overshootM <= 2, `route overshoots the destination by ${overshootM.toFixed(1)} m north`);
  assert.ok(meters < 210, `route is ${meters.toFixed(0)} m (was 269 m before multi-entrance routing)`);
});

test('a hall inside another building routes to that building', () => {
  const hall = get('b-abrahams-auditorium');
  const host = get('b-franklin-alper');
  assert.equal(hall.lat, host.lat);
  assert.equal(hall.lng, host.lng);
  assert.equal(hall.name_en, 'Abrahams Auditorium');   // the name stays its own
  assert.deepEqual(hall.nodes, host.nodes);
});
