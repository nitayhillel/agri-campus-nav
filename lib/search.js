// Bilingual destination search. Matches Hebrew names, English/transliterated names,
// room numbers and any search_aliases from config/overrides.json.
//
// Query words that say nothing about *where* a place is are ignored ("stopwords"):
// room 8 is officially "Classroom 8" and unofficially "חדר 8", so both queries must
// find it — and a query of just "חדר" must not hide everything that is not literally
// called that. Add to SEARCH_STOPWORDS to extend the list.

export function normalize(s) {
  return String(s || '')
    .normalize('NFKD')
    .replace(/[\u0591-\u05C7]/g, '')   // strip Hebrew niqqud / cantillation marks
    .replace(/["'`\u05F3\u05F4\u2018\u2019\u201C\u201D.,()\-\u2013\u2014/]/g, ' ')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();
}

// Words that carry no location information: the kind of place ("room", "classroom",
// "lab building", "floor") rather than which one. Hebrew forms cover the plural and the
// construct state; the leading-letter set below covers "החדר", "לחדר", "בחדר", ...
export const SEARCH_STOPWORDS = [
  'חדר', 'חדרים', 'חדרי',
  'כיתה', 'כיתות', 'כיתת',
  'בניין', 'בנייני', 'בנין', 'קומה', 'קומת', 'קומות',
  'room', 'rooms', 'classroom', 'class', 'classes',
  'building', 'buildings', 'floor', 'floors', 'level', 'levels',
];
const HEBREW_PREFIXES = ['ה', 'ו', 'ל', 'ב', 'מ', 'כ', 'ש'];

function isStopword(token) {
  if (SEARCH_STOPWORDS.includes(token)) return true;
  for (const p of HEBREW_PREFIXES) {
    if (token.length > p.length && token.startsWith(p) && SEARCH_STOPWORDS.includes(token.slice(p.length))) {
      return true;
    }
  }
  return false;
}

// "חדר 8" -> ["8"], "חדר" -> [], "soundproof room" -> ["soundproof"],
// "חדר8" -> ["8"] (no space between the word and the number).
export function queryTerms(query) {
  const q = normalize(query);
  if (!q) return [];
  const out = [];
  for (const token of q.split(' ')) {
    if (isStopword(token)) continue;
    const attached = SEARCH_STOPWORDS.find(
      (w) => token.startsWith(w) && token.length > w.length && /^[0-9]/.test(token.slice(w.length)),
    );
    out.push(attached ? token.slice(attached.length) : token);
  }
  return out;
}

function scoreField(field, term) {
  if (field === term) return 3;
  if (field.startsWith(term)) return 2;
  if (field.includes(term)) return 1;
  return -1;
}

export function searchDestinations(dests, query, limit = 20) {
  const terms = queryTerms(query);
  // Nothing left to match on (empty query, or only stopwords like "חדר"): show the
  // default list instead of filtering everything else out.
  if (!terms.length) return dests.slice(0, limit);
  const phrase = terms.join(' ');
  const scored = [];
  for (const d of dests) {
    // Own-name fields first: a room inherits its building name, so "kennedy leigh a"
    // must rank the building above the rooms inside it.
    const ownName = [d.name_en, d.name_he].map(normalize).filter(Boolean);
    const other = [d.building_en, d.building_he, ...(d.rooms || []), ...(d.search_aliases || [])]
      .map(normalize)
      .filter(Boolean);
    const fields = [...ownName, ...other];
    let total = 0;
    let matchedAll = true;
    for (const term of terms) {
      let best = -1;
      for (const f of fields) best = Math.max(best, scoreField(f, term));
      if (best < 0) { matchedAll = false; break; }
      total += best;
    }
    if (!matchedAll) continue;
    // A field holding the whole query outranks scattered token hits, and the
    // destination's own name outranks a match through its building name. Both are
    // taken (the better of the two) so a room whose number matches exactly is not
    // pushed below its building.
    const ownBonus = ownName.some((f) => f === phrase) ? 9
      : ownName.some((f) => f.startsWith(phrase)) ? 5
        : ownName.some((f) => f.includes(phrase)) ? 2 : 0;
    const otherBonus = other.some((f) => f === phrase) ? 6
      : other.some((f) => f.startsWith(phrase)) ? 3
        : other.some((f) => f.includes(phrase)) ? 1 : 0;
    total += Math.max(ownBonus, otherBonus);
    scored.push([total, d]);
  }
  scored.sort((a, b) => b[0] - a[0] || String(a[1].name_en).localeCompare(String(b[1].name_en)));
  return scored.slice(0, limit).map((s) => s[1]);
}
