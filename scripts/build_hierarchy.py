"""Build the building -> room hierarchy and locate buildings.

Inputs:
  config/rooms.json         hand-transcribed hierarchy (English legend)
  data/faculty-places.json  Google My Maps placemarks (name + lat/lng), from the faculty KML
  data/eng-tables.json      OCR of the English legend (used only as a cross-check)
  config/overrides.json     "buildings" section: manual lat/lng, kml_name, or same_as
                            ("same_as": "<building id>" copies that building's location,
                            for units that sit inside another building)

Outputs:
  data/hierarchy.json       full tree with locations and match reports
  public/data/hierarchy.json  same tree (app runtime copy; no room-level routing)
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
DATA = os.path.join(ROOT, 'data')
PUB = os.path.join(ROOT, 'public', 'data')

rooms_cfg = json.load(open(os.path.join(ROOT, 'config', 'rooms.json')))
overrides = json.load(open(os.path.join(ROOT, 'config', 'overrides.json')))
ov_b = overrides.get('buildings', {})
places = json.load(open(os.path.join(DATA, 'faculty-places.json')))
eng = json.load(open(os.path.join(DATA, 'eng-tables.json')))

def norm(s):
    return re.sub(r'[\s\-–—"\'׳״.,]', '', s or '')

# OCR room tokens seen in the English legend (for cross-checking room numbers)
ocr_tokens = set()
for t in eng['tables']:
    for r in t['rows']:
        for v in (r.get('room'), r.get('room_raw')):
            if v:
                ocr_tokens.update(re.findall(r'\d{1,4}', v))

report = {'located': [], 'ambiguous': [], 'unlocated': [], 'overrides_applied': [], 'rooms_not_seen_in_ocr': []}
buildings = []
for b in rooms_cfg['buildings']:
    bid = b['id']
    ov = ov_b.get(bid, {})
    entry = {'id': bid, 'name_en': b['name_en'], 'name_he': b.get('name_he'),
             'name_he_aliases': b.get('name_he_aliases', []), 'rooms': b['rooms'],
             'kml_name': None, 'lat': None, 'lng': None, 'location_source': None}

    # 1) manual lat/lng wins
    if 'lat' in ov and 'lng' in ov:
        entry.update(lat=ov['lat'], lng=ov['lng'], location_source='override')
        report['overrides_applied'].append(bid)
    elif 'same_as' in ov:
        # 2) the building this one sits inside (resolved after the loop, once the
        #    referenced building's own location is known). Wins over the automatic
        #    keyword match: an explicit statement beats a name guess.
        entry['same_as'] = ov['same_as']
    else:
        # 3) explicit KML name, or keyword search
        if 'kml_name' in ov:
            cand = [p for p in places if p['name'] == ov['kml_name']]
        elif b.get('kml_name') is None and 'kml_name' in b:
            cand = []
        elif b.get('kml_name'):
            cand = [p for p in places if p['name'] == b['kml_name']]
        else:
            kws = b.get('kml_keywords', [])
            cand = [p for p in places if any(k in p['name'] for k in kws)] if kws else []
        if len(cand) == 1:
            p = cand[0]
            entry.update(kml_name=p['name'], lat=p['lat'], lng=p['lng'], location_source='kml')
        elif len(cand) > 1:
            p = cand[0]
            entry.update(kml_name=p['name'], lat=p['lat'], lng=p['lng'], location_source='kml-ambiguous')
            report['ambiguous'].append({'id': bid, 'candidates': [c['name'] for c in cand]})
        else:
            report['unlocated'].append(bid)

    # The Hebrew name hand-written in config/rooms.json wins; the placemark name from
    # Google My Maps is only a fallback (it is often the department, not the building).
    if not entry.get('name_he'):
        entry['name_he'] = entry['kml_name']

    if entry['location_source'] in ('kml', 'kml-ambiguous', 'override'):
        report['located'].append(bid)

    # room numbers cross-check against OCR tokens
    for r in b['rooms']:
        if r['room'] and r['room'] not in ocr_tokens and re.sub(r'\D', '', r['room']) not in ocr_tokens:
            report['rooms_not_seen_in_ocr'].append(f"{bid}:{r['room']}")
    buildings.append(entry)

# resolve "same_as" chains now that every building has a location
by_id = {b['id']: b for b in buildings}


def resolve_same_as(building, seen=None):
    """Copy the location of the building named in `same_as`. Returns True on success."""
    seen = seen or set()
    target = building.get('same_as')
    if building['id'] in seen or (not target and building['lat'] is None):
        return False
    seen.add(building['id'])
    src = by_id.get(target)
    if src is None:
        return False
    if src['lat'] is None and not resolve_same_as(src, seen):
        return False
    if src['lat'] is None:
        return False
    # location only: this building keeps its own names
    building.update(lat=src['lat'], lng=src['lng'],
                    location_source=f"same-as:{src['id']}")
    building['same_as'] = src['id']
    return True


for b in buildings:
    if b['lat'] is not None or not b.get('same_as'):
        continue      # already located, or nothing to copy from
    if resolve_same_as(b):
        if b['id'] not in report['located']:
            report['located'].append(b['id'])
        report.setdefault('same_as_applied', []).append({'id': b['id'], 'target': b['same_as']})
    elif b['id'] in report['unlocated']:
        report.setdefault('same_as_failed', []).append({'id': b['id'], 'target': b.get('same_as')})

out = {'source': 'config/rooms.json + data/faculty-places.json', 'buildings': buildings}
json.dump(out, open(os.path.join(DATA, 'hierarchy.json'), 'w'), ensure_ascii=False, indent=1)
os.makedirs(PUB, exist_ok=True)
json.dump(out, open(os.path.join(PUB, 'hierarchy.json'), 'w'), ensure_ascii=False, separators=(',', ':'))

n_rooms = sum(len(b['rooms']) for b in buildings)
print(f'buildings: {len(buildings)}  rooms/units: {n_rooms}  located: {len(report["located"])}')
for k in ('ambiguous', 'unlocated', 'overrides_applied', 'same_as_applied', 'same_as_failed',
          'rooms_not_seen_in_ocr'):
    if report.get(k):
        print(k, json.dumps(report[k], ensure_ascii=False))
print('located:', len(report['located']), 'kml_ambiguous:', len(report['ambiguous']),
      'unlocated:', len(report['unlocated']))
