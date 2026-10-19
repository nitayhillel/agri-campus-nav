// Ground-cover guards on the shipped routing data.
//
// The app learned to tell lawns from pavement by looking at aerial imagery
// (scripts/imagery_groundcover.py), because OSM's leisure=park polygons say a
// piece of ground is open, not that you may cut across it. These tests read the
// two rasters that actually ship (no image libraries: plain zlib) and check that
// the routing graph agrees with them:
//
//   data/imagery-groundcover.png  the classifier's decision, 1 byte per pixel
//   public/data/groundcover.png   the router's final surface: green crossable,
//                                 red grass/tree removed, grey obstacles
//
// They are the regression test for "someone re-runs the pipeline with a
// different imagery mosaic / threshold and silently re-enables lawn crossing".
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { inflateSync } from 'node:zlib';

const root = new URL('../', import.meta.url);
const readJson = (p) => JSON.parse(readFileSync(new URL(p, root), 'utf8'));

/** Decode an 8-bit PNG (colour type 0 or 6, non-interlaced, any filters). */
function decodePng(path) {
  const buf = readFileSync(new URL(path, root));
  assert.deepEqual([...buf.subarray(0, 8)], [137, 80, 78, 71, 13, 10, 26, 10], `${path}: not a PNG`);
  let pos = 8;
  let width = 0, height = 0, colorType = 0;
  const idat = [];
  while (pos < buf.length) {
    const len = buf.readUInt32BE(pos);
    const tag = buf.toString('latin1', pos + 4, pos + 8);
    const body = buf.subarray(pos + 8, pos + 8 + len);
    pos += 12 + len;
    if (tag === 'IHDR') {
      width = body.readUInt32BE(0);
      height = body.readUInt32BE(4);
      assert.equal(body[8], 8, `${path}: 8-bit only`);
      colorType = body[9];
      assert.equal(body[12], 0, `${path}: interlaced PNGs are not supported`);
    } else if (tag === 'IDAT') {
      idat.push(body);
    } else if (tag === 'IEND') {
      break;
    }
  }
  assert.ok(colorType === 0 || colorType === 6, `${path}: colour type ${colorType}`);
  const bpp = colorType === 6 ? 4 : 1;
  const stride = width * bpp;
  const raw = inflateSync(Buffer.concat(idat));
  const out = new Uint8Array(height * stride);
  let prev = new Uint8Array(stride);
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)];
    const row = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    const cur = new Uint8Array(stride);
    for (let x = 0; x < stride; x++) {
      const a = x >= bpp ? cur[x - bpp] : 0;
      const b = prev[x];
      const c = x >= bpp ? prev[x - bpp] : 0;
      let pred = 0;
      if (filter === 1) pred = a;
      else if (filter === 2) pred = b;
      else if (filter === 3) pred = (a + b) >> 1;
      else if (filter === 4) {
        const p = a + b - c;
        const pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
        pred = pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      } else assert.equal(filter, 0, `${path}: filter ${filter}`);
      cur[x] = (row[x] + pred) & 0xff;
    }
    out.set(cur, y * stride);
    prev = cur;
  }
  return { width, height, bpp, data: out, px: (x, y) => out.subarray((y * width + x) * bpp, (y * width + x + 1) * bpp) };
}

const meta = readJson('data/imagery-groundcover.json');
const cover = decodePng('data/imagery-groundcover.png');
const walkable = readJson('public/data/walkable.json');
const sheet = decodePng('public/data/groundcover.png');
const graph = readJson('public/data/graph.json');

// Same local metre frame the pipeline uses (scripts/walkable.py).
const LAT0 = 31.906, LON0 = 34.806;
const MLAT = 111320, MLON = 111320 * Math.cos((LAT0 * Math.PI) / 180);

/** (lat, lng) -> raster pixel, exactly as GroundMask.px() in the pipeline. */
function pixelOf(rasterMeta, lat, lng) {
  const [s, w, n, e] = rasterMeta.bbox;
  const x0 = (w - LON0) * MLON, y1 = (n - LAT0) * MLAT;
  const res = rasterMeta.px_per_m;
  return [
    Math.min(cover.width - 1, Math.floor(((lng - LON0) * MLON - x0) * res)),
    Math.min(cover.height - 1, Math.floor((y1 - (lat - LAT0) * MLAT) * res)),
  ];
}

const CLASS = { other: 0, paved: 1, grass: 2, tree: 3 };

test('the imagery classifier output matches its metadata', () => {
  assert.equal(cover.bpp, 1);
  assert.equal(cover.width, meta.width);
  assert.equal(cover.height, meta.height);
  assert.ok(meta.bbox[2] > meta.bbox[0] && meta.bbox[3] > meta.bbox[1]);
  for (const [x, y] of [[0, 0], [cover.width - 1, cover.height - 1], [100, 100]]) {
    assert.ok(cover.px(x, y)[0] <= 3, `pixel ${x},${y} is not a class`);
  }
});

test('Koret Plaza reads as lawn, not pavement', () => {
  // The open ground between Franklin Alper/Fribourg/Kennedy-Leigh B and
  // Kennedy-Leigh A: mown grass with trees at its edges on the aerial imagery.
  for (const [lat, lng] of [[31.90528, 34.80316], [31.90532, 34.80320], [31.90536, 34.80316]]) {
    const [x, y] = pixelOf(meta, lat, lng);
    assert.equal(cover.px(x, y)[0], CLASS.grass, `Koret Plaza ${lat},${lng} is not grass`);
  }
});

test('the classifier still finds both pavement and vegetation on campus', () => {
  const counts = [0, 0, 0, 0];
  for (let i = 0; i < cover.data.length; i++) counts[cover.data[i]] += 1;
  const total = cover.data.length;
  const frac = (k) => counts[k] / total;
  assert.ok(frac(CLASS.grass) > 0.15, `grass ${(frac(CLASS.grass) * 100).toFixed(1)}% of campus`);
  assert.ok(frac(CLASS.tree) > 0.02, `tree ${(frac(CLASS.tree) * 100).toFixed(1)}%`);
  assert.ok(frac(CLASS.paved) > 0.08, `paved ${(frac(CLASS.paved) * 100).toFixed(1)}%`);
});

test('the router removed vegetated ground from its crossable surface', () => {
  const gc = walkable.ground_cover;
  assert.ok(gc, 'walkable.json has no ground_cover section');
  assert.ok(gc.veg_m2_in_crossable > 1000, `${gc.veg_m2_in_crossable} m2 of vegetation removed`);
  assert.ok(gc.crossable_m2_after < gc.crossable_m2_before,
    `crossable ground did not shrink (${gc.crossable_m2_before} -> ${gc.crossable_m2_after})`);
  const gm = walkable.ground_mask;
  assert.ok(gm?.image === '/data/groundcover.png');
  assert.equal(sheet.width, gm.width);
  assert.equal(sheet.height, gm.height);
  assert.equal(sheet.bpp, 4);
});

const SURFACE = { crossable: [46, 160, 86], removed: [214, 86, 86], obstacle: [120, 120, 120] };

function surfaceAt(lat, lng) {
  const [x, y] = pixelOf(walkable.ground_mask, lat, lng);
  const [r, g, b, a] = sheet.px(x, y);
  if (a === 0) return 'none';
  for (const [name, [rr, gg, bb]] of Object.entries(SURFACE)) {
    if (Math.abs(r - rr) <= 2 && Math.abs(g - gg) <= 2 && Math.abs(b - bb) <= 2) return name;
  }
  return `rgb(${r},${g},${b})`;
}

test('the shipped map raster uses only its documented colours', () => {
  const seen = new Set();
  for (let y = 0; y < sheet.height; y += 3) {
    for (let x = 0; x < sheet.width; x += 3) {
      const [r, g, b, a] = sheet.px(x, y);
      seen.add(a === 0 ? 'none' : `${r},${g},${b}`);
    }
  }
  const allowed = new Set(['none', ...Object.values(SURFACE).map((c) => c.join(','))]);
  for (const c of seen) assert.ok(allowed.has(c), `unexpected colour ${c}`);
});

test('no shortcut edge runs across ground the imagery says is lawn', () => {
  const [s, w, n, e] = walkable.ground_mask.bbox;
  const metres = (a, b) => {
    const k = Math.cos((a[0] * Math.PI) / 180);
    return Math.hypot((b[0] - a[0]) * 111320, (b[1] - a[1]) * 111320 * k);
  };
  const offenders = [];
  for (const edge of graph.edges) {
    if (edge.length <= 3) continue;             // mapped walkway, not a cut-across
    const a = graph.nodes[edge[0]];
    const b = graph.nodes[edge[1]];
    const len = metres(a, b);
    const steps = Math.max(2, Math.ceil(len));
    let run = 0;
    let worst = 0;
    for (let i = 1; i < steps; i++) {
      const t = i / steps;
      const lat = a[0] + (b[0] - a[0]) * t;
      const lng = a[1] + (b[1] - a[1]) * t;
      if (lat < s || lat > n || lng < w || lng > e) continue;
      if (surfaceAt(lat, lng) === 'removed') {
        run += len / steps;
        worst = Math.max(worst, run);
      } else {
        run = 0;                                 // a crossing may clip a pixel or two
      }
    }
    if (worst > 4) offenders.push({ from: a, to: b, metres: worst.toFixed(1) });
  }
  assert.deepEqual(offenders.slice(0, 5), [],
    `${offenders.length} shortcut edges cross more than 4 m of lawn (first: ${JSON.stringify(offenders[0])})`);
});

test('Koret Plaza lawn is not a crossing any more', () => {
  // Three points in the open lawn, at least 7 m from every mapped footway (so
  // the walkway buffer cannot explain them). They must be removed vegetation.
  for (const [lat, lng] of [[31.90528, 34.80316], [31.90532, 34.80320], [31.90536, 34.80316]]) {
    assert.equal(surfaceAt(lat, lng), 'removed', `lawn at ${lat},${lng} is still crossable`);
  }
});

test('pavement next to a walkway is still crossable', () => {
  // The plaza rim / forecourt south of Kennedy-Leigh A: a mapped walkway runs
  // through it, and the pipeline keeps a strip of ground around every walkway.
  const west = graph.entrances.find((x) => x.building === 'kennedy-leigh-a' && x.label === 'west');
  const [lat, lng] = graph.nodes[west.node];
  assert.ok(Number.isFinite(lat) && Number.isFinite(lng));
  const surface = surfaceAt(lat, lng);
  assert.ok(surface === 'crossable' || surface === 'obstacle', `door surface is ${surface}`);
});
