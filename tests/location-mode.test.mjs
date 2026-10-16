// The app is GPS-only. Tapping the map sets a manual position ONLY on /click,
// which exists for testing and desktop use. This guards against wiring the tap
// handler back into the main page (or into CampusMap unconditionally).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('the main page does not accept a tapped position', () => {
  const page = read('app/page.tsx');
  assert.match(page, /<Navigator tapToSet=\{false\}/, 'main page must render the navigator with tapToSet={false}');
  assert.ok(!page.includes('onMapTap'), 'main page must not wire onMapTap');
});

test('/click is the only place that turns tap-to-set on', () => {
  const click = read('app/click/page.tsx');
  assert.match(click, /<Navigator tapToSet/, '/click must render the navigator with tapToSet');
  const nav = read('components/Navigator.tsx');
  // the handler is passed only when tapToSet is set
  assert.match(nav, /onMapTap=\{tapToSet \?/);
  assert.match(nav, /if \(!tracking && !userPos\) setStatus\(\{ key: tapToSet \? 'tapToLocate' : 'gpsToLocate' \}\)/);
});

test('the map itself ignores taps when no handler is given', () => {
  const map = read('components/CampusMap.tsx');
  assert.match(map, /onMapTap\?:/, 'onMapTap must be optional');
  assert.match(map, /if \(tapRef\.current\) \{/, 'the click listener must be bound only when a handler exists');
});

test('GPS stays the source of the position on both pages', () => {
  const nav = read('components/Navigator.tsx');
  assert.match(nav, /navigator\.geolocation\.watchPosition/, 'GPS watch must stay wired');
});
