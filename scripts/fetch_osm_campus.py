#!/usr/bin/env python3
"""Fetch detailed OSM data for the HU Faculty of Agriculture campus.

Two result sets:
  osm-campus-core.json    - core campus bbox: highways, buildings, landuse, leisure,
                            natural, waterway, railway, barrier ways + relations,
                            plus all their nodes, with full geometry.
  osm-campus-context.json - wider ring: roads/railways around campus + POI nodes
                            (amenity, shop, leisure, tourism, entrance, barrier,
                            bus stops, public transport).
"""
import json, os, time, urllib.request, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, '..', 'data')
os.makedirs(DATA, exist_ok=True)

CORE = '31.9005,34.7995,31.9125,34.8135'
RING = '31.8970,34.7940,31.9160,34.8190'

QUERIES = {
    'osm-campus-core.json':
        '[out:json][timeout:240];'
        f'(way["highway"]({CORE});'
        f'way["building"]({CORE});'
        f'way["landuse"]({CORE});'
        f'way["leisure"]({CORE});'
        f'way["natural"]({CORE});'
        f'way["waterway"]({CORE});'
        f'way["railway"]({CORE});'
        f'way["barrier"]({CORE});'
        f'relation({CORE}););'
        '(._;>;);out geom;',
    'osm-campus-context.json':
        '[out:json][timeout:240];'
        f'(way["highway"]({RING});'
        f'way["railway"]({RING});'
        f'node["amenity"]({RING});'
        f'node["shop"]({RING});'
        f'node["leisure"]({RING});'
        f'node["tourism"]({RING});'
        f'node["entrance"]({RING});'
        f'node["barrier"]({RING});'
        f'node["highway"]({RING});'
        f'node["public_transport"]({RING}););'
        'out geom;',
}

ENDPOINTS = [
    'https://overpass.private.coffee/api/interpreter',
    'https://overpass-api.de/api/interpreter',
    'https://overpass.kumi.systems/api/interpreter',
    'https://overpass.nchc.org.tw/api/interpreter',
]


def fetch(query, timeout=300):
    body = urllib.parse.urlencode({'data': query}).encode()
    last = None
    for ep in ENDPOINTS:
        for attempt in range(2):
            try:
                req = urllib.request.Request(
                    ep, data=body,
                    headers={'User-Agent': 'agri-campus-nav/1.0 (research build; see repo README)'})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    raw = r.read()
                d = json.loads(raw)
                if len(d.get('elements', [])) > 0:
                    print(f'  OK via {ep} (attempt {attempt + 1}): {len(d["elements"])} elements, {len(raw)/1e6:.1f} MB')
                    return d
                last = f'{ep}: empty result'
            except Exception as e:
                last = f'{ep}: {e}'
                print('  fail:', last)
                time.sleep(2)
    raise RuntimeError('all endpoints failed: ' + str(last))


for fname, q in QUERIES.items():
    out = os.path.join(DATA, fname)
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        print('skip (exists):', fname)
        continue
    print('fetching', fname)
    d = fetch(q)
    with open(out, 'w') as f:
        json.dump(d, f)
    print('saved', out)
