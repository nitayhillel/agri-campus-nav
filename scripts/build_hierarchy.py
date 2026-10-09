"""Build the building -> room hierarchy and locate buildings.

Inputs:
  config/rooms.json         hand-transcribed hierarchy (English legend)
  data/faculty-places.json  Google My Maps placemarks (name + lat/lng), from the faculty KML
  data/eng-tables.json      OCR of the English legend (used only as a cross-check)
  config/overrides.json     "buildings" section: manual lat/lng or kml_name per building id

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
    entry = {'id': bid, 'name_en': b['name_en'], 'rooms': b['rooms'],
             'kml_name': None, 'lat': None, 'lng': None, 'location_source': None}

    # 1) manual lat/lng wins
    if 'lat' in ov and 'lng' in ov:
        entry.update(lat=ov['lat'], lng=ov['lng'], location_source='override')
        report['overrides_applied'].append(bid)
    else:
        # 2) explicit KML name, or keyword search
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

    if entry['location_source'] in ('kml', 'kml-ambiguous', 'override'):
        report['located'].append(bid)

    # room numbers cross-check against OCR tokens
    for r in b['rooms']:
        if r['room'] and r['room'] not in ocr_tokens and re.sub(r'\D', '', r['room']) not in ocr_tokens:
            report['rooms_not_seen_in_ocr'].append(f"{bid}:{r['room']}")
    buildings.append(entry)

out = {'source': 'config/rooms.json + data/faculty-places.json', 'buildings': buildings}
json.dump(out, open(os.path.join(DATA, 'hierarchy.json'), 'w'), ensure_ascii=False, indent=1)
os.makedirs(PUB, exist_ok=True)
json.dump(out, open(os.path.join(PUB, 'hierarchy.json'), 'w'), ensure_ascii=False, separators=(',', ':'))

n_rooms = sum(len(b['rooms']) for b in buildings)
print(f'buildings: {len(buildings)}  rooms/units: {n_rooms}  located: {len(report["located"])}')
for k in ('ambiguous', 'unlocated', 'overrides_applied', 'rooms_not_seen_in_ocr'):
    print(k, json.dumps(report[k], ensure_ascii=False))
