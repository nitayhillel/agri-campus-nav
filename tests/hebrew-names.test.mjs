// The official Hebrew destination list (building + room, as printed by the faculty).
// Every line must find its destination: this is the regression set for the Hebrew names
// in config/rooms.json. Queries are written the way a student would type them.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { searchDestinations } from '../lib/search.js';

const dests = JSON.parse(readFileSync(new URL('../public/data/destinations.json', import.meta.url)));
const byId = new Map(dests.map((d) => [d.id, d]));

const OFFICIAL = [
  // units and services
  ['אריוביץ׳ ב מי תהום', 'r-ariowitsch-b-3'],
  ['לובל קרקע ומים', 'r-lubell-0'],
  ['וולקני כלכלה', 'r-volcani-0'],
  ['אריוביץ׳ ג׳ בעלי חיים', 'r-ariowitsch-c-0'],
  ['פריבורג ביוכימיה', 'r-fribourg-2'],
  ['לאוטרמן מח״צ ומיקרו', 'r-lauterman-0'],
  ['איזנברג אנטומולוגיה', 'r-eisenberg-0'],
  ['וטרינריה 020', 'r-veterinary-school-0'],
  ['קנדי לי ב׳ ספריה אגודת הסטודנטים', 'r-kennedy-leigh-b-library-8'],
  ['דיקנט הסטודנטים', 'b-dean-of-student-affairs'],
  ['צריף 11 חדר תינוקייה', 'r-cabin-11-0'],
  // classrooms
  ['פרנקלין אלפר 1', 'r-franklin-alper-0'],
  ['פרנקלין אלפר 2', 'r-franklin-alper-1'],
  ['פרנקלין אלפר 3', 'r-franklin-alper-2'],
  ['פרנקלין אלפר 5', 'r-franklin-alper-3'],
  ['פרנקלין אלפר 6', 'r-franklin-alper-4'],
  ['יק״א 7', 'r-ica-pica-0'],
  ['קנדי לי א׳ 8', 'r-kennedy-leigh-a-0'],
  ['קנדי לי א׳ 9', 'r-kennedy-leigh-a-1'],
  ['קנדי לי א׳ 10', 'r-kennedy-leigh-a-2'],
  ['קנדי לי א׳ 11', 'r-kennedy-leigh-a-3'],
  ['קנדי לי א׳ חדר רעש', 'r-kennedy-leigh-a-4'],
  ['אודיטוריום אברהמס 15', 'r-abrahams-auditorium-0'],
  ['יק״א 19', 'r-ica-pica-3'],
  ['יק״א 20', 'r-ica-pica-4'],
  // halls and special rooms
  ['אודיטוריום אריוביץ׳', 'r-ariowitsch-auditorium-0'],
  ['מדעי הצמח בניין A כיתת אתרוג', 'r-plant-institute-a-1'],
  ['מדעי הצמח בניין H 311', 'r-plant-institute-h-3'],
  ['מדעי הצמח בניין A אולם זימן', 'r-plant-institute-a-2'],
  ['צריף 8 חדר ישיבות', 'r-cabin-8-0'],
  ['קנדי לי ב׳ ספרייה 101', 'r-kennedy-leigh-b-library-0'],
  ['קנדי לי ב׳ ספרייה 102', 'r-kennedy-leigh-b-library-1'],
  ['קנדי לי ב׳ ספרייה 103', 'r-kennedy-leigh-b-library-2'],
  ['קנדי לי ב׳ ספרייה 104', 'r-kennedy-leigh-b-library-3'],
  ['קנדי לי ב׳ ספרייה 105', 'r-kennedy-leigh-b-library-4'],
  ['קנדי לי ב׳ ספרייה 106', 'r-kennedy-leigh-b-library-5'],
  ['קנדי לי ב׳ ספרייה 108', 'r-kennedy-leigh-b-library-6'],
  ['קנדי לי ב׳ ספרייה 109', 'r-kennedy-leigh-b-library-7'],
  ['קנדי לי ג׳ מקלט 115', 'r-kennedy-leigh-c-0'],
  ['לימודי חוץ מקלט', 'r-division-external-studies-0'],
  ['לימודי חוץ כיתה', 'r-division-external-studies-1'],
  ['צריף 9 כיתה 9א׳', 'r-cabin-9-0'],
  ['צריף 9 כיתה 9ב׳', 'r-cabin-9-1'],
  ['מעונות בית ריזפלד כיתה', 'r-reisfeld-guest-house-0'],
  ['מוסקונה מועדון סגל', 'r-moscona-0'],
  ['אריוביץ׳ ג׳ כיתה בעלי חיים', 'r-ariowitsch-c-0'],
  // labs
  ['אריוביץ ב׳ אגרואקולוגיה מעבדה 3', 'r-ariowitsch-b-0'],
  ['אריוביץ ב׳ קרקע ומים מעבדה 4', 'r-ariowitsch-b-1'],
  ['אריוביץ ב׳ קרקע ומים מעבדה 5', 'r-ariowitsch-b-2'],
  ['פריבורג מעבדה 12', 'r-fribourg-0'],
  ['יק״א ביוטכנולוגיה מעבדה 14', 'r-ica-pica-1'],
  ['פריבורג מעבדה 18', 'r-fribourg-1'],
  ['קנדי לי א׳ מעבדה 101', 'r-kennedy-leigh-a-5'],
  ['קנדי לי א׳ מעבדה 110', 'r-kennedy-leigh-a-6'],
  ['קנדי לי א׳ מעבדה 201', 'r-kennedy-leigh-a-7'],
  ['קנדי לי א׳ מעבדה 210', 'r-kennedy-leigh-a-8'],
  ['פרנקלין אלפר מטבח לימודי', 'r-franklin-alper-5'],
  ['בניין מעבדות הוראה קומת כניסה מעבדה 11', 'r-laboratory-teaching-building-0'],
  ['בניין מעבדות הוראה קומת כניסה מעבדה 12', 'r-laboratory-teaching-building-1'],
  ['בניין מעבדות הוראה קומה 1 מעבדה 21', 'r-laboratory-teaching-building-2'],
  ['בניין מעבדות הוראה קומה 1 מעבדה 22', 'r-laboratory-teaching-building-3'],
];

test('every destination has a Hebrew name', () => {
  const missing = dests.filter((d) => !d.name_he && !d.building_he).map((d) => d.id);
  assert.deepEqual(missing, [], `destinations without any Hebrew name: ${missing.join(', ')}`);
});

test('every line of the official Hebrew list finds its destination', () => {
  const failures = [];
  for (const [query, id] of OFFICIAL) {
    const top = searchDestinations(dests, query, 3).map((d) => d.id);
    if (!top.includes(id)) failures.push(`${query} -> expected ${id}, got ${top.join(', ') || '(nothing)'}`);
  }
  assert.deepEqual(failures, []);
});

test('the official list is fully covered by the app destinations', () => {
  const unknown = OFFICIAL.filter(([, id]) => !byId.has(id)).map(([, id]) => id);
  assert.deepEqual(unknown, []);
});

test('alternate Hebrew names still resolve (aliases)', () => {
  const cases = [
    ['קנדי לי סמית', 'r-kennedy-leigh-c-0'],   // Kennedy-Leigh C is the Smith building
    ['סמית', 'r-kennedy-leigh-c-0'],
    ['הדסה', 'r-plant-institute-h-'],          // Google My Maps name of Plant Institute H
    ['פיטוטרון', 'r-plant-institute-a-'],      // ditto for Plant Institute A
    ['בית רייספלד', 'r-reisfeld-guest-house-0'],
    ['ביוטכנולוגיה', 'r-ica-pica-1'],
    ['אגרואקולוגיה', 'r-ariowitsch-b-0'],
    ['חדר סמינרים', 'r-ariowitsch-c-0'],
    ['בעלי חיים', 'r-ariowitsch-c-'],
    ['Animal Sciences Seminar Room', 'r-ariowitsch-c-0'],
    ['מרכז מחשבים', 'r-moscona-1'],
  ];
  const failures = [];
  for (const [query, prefix] of cases) {
    const top = searchDestinations(dests, query, 3).map((d) => d.id);
    if (!top.some((id) => id.startsWith(prefix))) failures.push(`${query} -> ${top.join(', ') || '(nothing)'}`);
  }
  assert.deepEqual(failures, []);
});

test('Hebrew names are wired to the right place', () => {
  const expect = {
    'b-kennedy-leigh-c': { building_he: 'קנדי לי ג׳' },
    'r-kennedy-leigh-c-0': { name_he: 'מקלט 115' },
    'r-lubell-0': { name_he: 'קרקע ומים' },
    'r-kennedy-leigh-a-0': { name_he: 'כיתה 8' },
    'r-veterinary-school-0': { name_he: 'חדר 020' },
    'r-abrahams-auditorium-0': { name_he: 'אודיטוריום 15' },
    'r-plant-institute-h-3': { name_he: 'חדר 311', rooms: ['311'] },
    'r-ariowitsch-c-0': { name_he: 'כיתה בעלי חיים' },
    'r-lauterman-0': { name_he: 'מח״צ ומיקרו' },
    'b-plant-institute-h': { name_he: 'מדעי הצמח בניין H' },
    'r-plant-institute-a-2': { name_he: 'אולם זימן' },
    'r-cabin-11-0': { name_he: 'חדר תינוקייה' },
    'r-laboratory-teaching-building-3': { name_he: 'מעבדה 22 (קומה 1)' },
  };
  for (const [id, fields] of Object.entries(expect)) {
    const d = byId.get(id);
    assert.ok(d, `missing destination ${id}`);
    for (const [k, v] of Object.entries(fields)) assert.deepEqual(d[k], v, `${id}.${k}`);
  }
  // the U+200E that crept into the Google My Maps name is gone
  assert.equal(byId.get('b-laboratory-teaching-building').name_he, 'בניין מעבדות הוראה');
});
