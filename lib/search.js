// Bilingual destination search. Matches Hebrew names, English/transliterated names,
// room numbers and any search_aliases from config/overrides.json.

export function normalize(s) {
  return String(s || '')
    .normalize('NFKD')
    .replace(/[\u0591-\u05C7]/g, '')   // strip Hebrew niqqud / cantillation marks
    .replace(/["'`\u05F3\u05F4\u2018\u2019\u201C\u201D.,()\-\u2013\u2014/]/g, ' ')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();
}

export function searchDestinations(dests, query, limit = 20) {
  const q = normalize(query);
  if (!q) return dests.slice(0, limit);
  const scored = [];
  for (const d of dests) {
    const fields = [d.name_en, d.name_he, d.building_en, d.building_he, ...(d.rooms || []), ...(d.search_aliases || [])]
      .map(normalize)
      .filter(Boolean);
    let best = -1;
    for (const f of fields) {
      if (f === q) best = Math.max(best, 3);
      else if (f.startsWith(q)) best = Math.max(best, 2);
      else if (f.includes(q)) best = Math.max(best, 1);
    }
    if (best >= 0) scored.push([best, d]);
  }
  scored.sort((a, b) => b[0] - a[0] || String(a[1].name_en).localeCompare(String(b[1].name_en)));
  return scored.slice(0, limit).map((s) => s[1]);
}
