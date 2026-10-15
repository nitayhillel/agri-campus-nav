// Search behaviour: stopwords ("חדר", "room", ...) must not hide results, and
// room numbers must be reachable with or without them.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { searchDestinations, queryTerms, SEARCH_STOPWORDS } from '../lib/search.js';

const dests = JSON.parse(readFileSync(new URL('../public/data/destinations.json', import.meta.url)));

const ids = (q, limit) => searchDestinations(dests, q, limit).map((d) => d.id);

test('a query of only stopwords behaves like an empty query', () => {
  for (const q of ['חדר', 'חדרים', 'החדר', 'כיתה', 'room', 'classroom', '  חדר  ']) {
    assert.deepEqual(ids(q, 25), ids('', 25), `query ${JSON.stringify(q)} filtered results`);
  }
});

test('stopwords are stripped from mixed queries', () => {
  assert.deepEqual(queryTerms('חדר 8'), ['8']);
  assert.deepEqual(queryTerms('classroom 8'), ['8']);
  assert.deepEqual(queryTerms('חדר8'), ['8']);      // no space
  assert.deepEqual(queryTerms('כיתה 101'), ['101']);
  assert.deepEqual(queryTerms('soundproof room'), ['soundproof']);
  assert.deepEqual(queryTerms('חדר'), []);
});

test('"חדר 8" finds Classroom 8, exactly like "8" alone', () => {
  for (const q of ['8', 'חדר 8', 'חדר8', 'classroom 8', 'room 8', 'כיתה 8']) {
    assert.equal(ids(q, 5)[0], 'r-kennedy-leigh-a-0', `query ${JSON.stringify(q)}`);
  }
});

test('a place legitimately named with a stopword is still found', () => {
  // 'חדר סמינרים בעלי חיים' is a real destination name
  const r = searchDestinations(dests, 'חדר סמינרים', 10);
  assert.ok(r.some((d) => (d.name_he || '').includes('סמינרים')), 'seminar room not found');
});

test('several tokens must all match, and may match different fields', () => {
  // building name + room number
  const r = searchDestinations(dests, 'kennedy 110', 10).map((d) => d.id);
  assert.ok(r.includes('b-kennedy-leigh-a'), `kennedy 110 -> ${r.join(',')}`);
  // a token that matches nothing rules the entry out
  assert.equal(searchDestinations(dests, 'kennedy zzz', 10).length, 0);
});

test('the whole-phrase match still wins', () => {
  const r = searchDestinations(dests, 'kennedy leigh a', 5);
  assert.equal(r[0].id, 'b-kennedy-leigh-a');
});

test('the stopword list is exported for the app to keep in sync', () => {
  assert.ok(SEARCH_STOPWORDS.includes('חדר'));
});
