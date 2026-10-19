#!/usr/bin/env python3
"""Build walkable-ground areas and add shortcut edges to the routing graph.

Stage 2 of the data pipeline (run after build_app_data.py, which writes the
OSM-only graph). It answers, for the whole precinct, "where may a person walk
off the mapped walkway network?" and uses that to add shortcut edges.

Inputs
  data/osm-campus-core.json   OSM dump (walkable/obstacle polygons are picked
                              from it with the rules in config/overrides.json)
  config/overrides.json       'walkable' section: params, per-way include /
                              exclude, and hand-drawn areas + obstacles
  public/data/graph.json      the OSM-only walkway graph

Outputs
  public/data/graph.json      same graph + shortcut edges [a, b, metres, cost]
                              (cost is metres * off_path_penalty; the app's
                              router minimises cost but reports true metres)
  public/data/walkable.json   areas + obstacles, for the /walkability review map
  data/walkable-areas.json    same, with provenance, for the repo record
  data/walkable-edges.json    every shortcut edge with its saving, for review
  data/_walkable-mask.png     debug raster (gitignored)

Usage: python3 scripts/build_walkable.py [--no-graph]
"""
import json
import os
import sys

import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
DATA = os.path.join(ROOT, 'data')
PUB = os.path.join(ROOT, 'public')
sys.path.insert(0, HERE)

from walkable import (GroundMask, VegetationMask, extract_osm, find_shortcuts,  # noqa: E402
                      load_ground_cover, way_polygon, access_nodes, haversine,
                      HARD_BLOCK_KINDS, DEFAULT_WALKABLE_RULES, DEFAULT_OBSTACLE_RULES)
from raster_png import write_rgba_png  # noqa: E402


def hard_blocker_mask(obstacles, bbox, px_per_m):
    """Raster of things a person cannot cross: buildings, walls, fences, water..."""
    hard = GroundMask(tuple(bbox), px_per_m=px_per_m)
    linear = {'wall', 'fence', 'hedge', 'city_wall', 'retaining_wall', 'guard_rail',
              'bridge:railing', 'tree_row'}
    for o in obstacles:
        if o.get('kind') not in HARD_BLOCK_KINDS:
            continue
        if o.get('line'):
            hard.stroke_lines([o['line']], width_m=0.6)
        elif o['kind'] in linear and o.get('polygon'):
            hard.stroke_lines([o['polygon']], width_m=0.5)
        elif o.get('polygon'):
            hard.fill_polygons([o['polygon']])
    return hard

# South, west, north, east: exactly the poster overlay bounds (the campus the
# app can show and route in). Nothing outside is treated as walkable ground, so
# no shortcut is created in the surrounding neighbourhood.
DEFAULT_BBOX = [31.9022876, 34.7967593, 31.9083710, 34.8068925]


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path) as fh:
        return json.load(fh)


def main():
    conf = load_json(os.path.join(ROOT, 'config', 'overrides.json'), {})
    wconf = conf.get('walkable', {})
    params = {
        'enabled': True,
        'raster_px_m': 1.0,
        'bbox': DEFAULT_BBOX,
        'max_shortcut_m': 110.0,
        'off_path_penalty': 1.25,
        'min_saving_m': 8.0,
        'min_saving_frac': 0.05,
        'max_edges_per_node': 6,
        'obstacle_buffer_m': 1.0,
        'end_trim_m': 2.0,
        'access_radius_m': 45.0,
        'max_access_nodes': 6,
        'gap_bridge_m': 4.0,
        'end_free_m': 10.0,
        # Ground-cover (imagery) settings; see config/overrides.json -> walkable.ground_cover
        'final_leg_veg_m': 10.0,    # lawn allowed on the final approach to a destination
        'door_leg_veg_m': 10.0,     # same, for a named entrance (the door's own path)
    }
    # Only ground inside the faculty counts; the poster covers streets and
    # neighbours too, and those must not become cut-across areas.
    boundary_conf = wconf.get('campus_boundary', {'osm_way_ids': [87092849]})
    params.update({k: v for k, v in wconf.get('params', {}).items() if not k.startswith('_')})
    rules = wconf.get('osm_rules', {})
    walk_rules = rules.get('walkable', DEFAULT_WALKABLE_RULES)
    obst_rules = rules.get('obstacles', DEFAULT_OBSTACLE_RULES)

    core = load_json(os.path.join(DATA, 'osm-campus-core.json'), {'elements': []})
    boundary_conf0 = wconf.get('campus_boundary', {'osm_way_ids': [87092849]})
    osm_walk, osm_obst = extract_osm(core, params['bbox'], walk_rules, obst_rules,
                                     skip_ids=boundary_conf0.get('osm_way_ids', []))

    exclude_ids = set(wconf.get('exclude_osm_ways', []))
    exclude_names = set(wconf.get('exclude_osm_names', []))

    def keep(rec):
        if rec['osm_id'] in exclude_ids or (rec['name'] and rec['name'] in exclude_names):
            return False
        return True

    osm_walk = [r for r in osm_walk if keep(r)]
    for r in osm_walk:
        r['source'] = r.get('source', 'osm')
    for r in osm_obst:
        r['source'] = 'osm'

    # Hand-drawn / verified areas (imagery, field survey, user) and extra
    # obstacles come from config/overrides.json. They win over OSM.
    for a in wconf.get('include_areas', []):
        a.setdefault('source', 'manual')
        a.setdefault('kind', 'open-ground')
        osm_walk.append(a)
    extra_obst = list(wconf.get('extra_obstacles', []))
    remove_areas = wconf.get('remove_areas', [])

    def ring(rec):
        return rec.get('polygon') or rec.get('line')

    def contains_any(rec, pts):
        """Is the centroid of rec inside one of the remove_areas polygons?"""
        poly = rec.get('polygon')
        if not poly:
            return False
        clat = sum(p[0] for p in poly) / len(poly)
        clng = sum(p[1] for p in poly) / len(poly)
        for rm in remove_areas:
            rp = np.array(rm['polygon'], np.float32)[:, ::-1]  # -> x, y (lng, lat)
            if cv2.pointPolygonTest(rp, (clng, clat), False) >= 0:
                return True
        return False

    walk_areas = [r for r in osm_walk if not contains_any(r, None)]
    obst_areas = [r for r in osm_obst if not contains_any(r, None)] + extra_obst
    for rm in remove_areas:
        obst_areas.append({'name': rm.get('name'), 'kind': rm.get('kind', 'excluded'),
                           'source': 'manual', 'polygon': rm['polygon']})

    # ---- raster: walkable ground inside the campus, minus obstacles ------
    ground = GroundMask(tuple(params['bbox']), px_per_m=float(params['raster_px_m']))
    boundary = GroundMask(tuple(params['bbox']), px_per_m=float(params['raster_px_m']))
    boundary_polys = []
    for wid in boundary_conf.get('osm_way_ids', []):
        poly = way_polygon(core, wid)
        if poly is None:
            raise SystemExit(f'campus_boundary: OSM way {wid} is missing or not a closed ring')
        boundary_polys.append(poly)
    boundary_polys += [p['polygon'] for p in boundary_conf.get('polygons', [])]
    boundary.fill_polygons(boundary_polys)
    index_map = np.zeros((ground.rows, ground.cols), np.int32)
    for k, a in enumerate(walk_areas, start=1):
        pts = np.round(np.array([ground.px(la, lo) for la, lo in a['polygon']], np.float32)).astype(np.int32)
        cv2.fillPoly(ground.mask, [pts], 255)
        cv2.fillPoly(index_map, [pts], k)

    if boundary.mask.any():
        ground.mask[boundary.mask == 0] = 0   # nothing outside the faculty is walkable
    ground.close_gaps(float(params.get('gap_bridge_m', 0.0)))
    if boundary.mask.any():
        ground.mask[boundary.mask == 0] = 0   # closing must not spill past the fence

    obstacles = np.zeros_like(ground.mask)
    obst_mask = GroundMask(tuple(params['bbox']), px_per_m=float(params['raster_px_m']))
    linear_kinds = {'wall', 'fence', 'hedge', 'city_wall', 'retaining_wall', 'guard_rail',
                    'tree_row', 'bridge:railing'}
    n_lin = 0
    for o in obst_areas:
        if o.get('line'):
            obst_mask.stroke_lines([o['line']], width_m=0.6)
            n_lin += 1
        elif o.get('kind') in linear_kinds and o.get('polygon'):
            # A closed barrier way is a wall/fence ring, not a filled block: stroke it.
            obst_mask.stroke_lines([o['polygon']], width_m=0.5)
            n_lin += 1
        elif o.get('polygon'):
            obst_mask.fill_polygons([o['polygon']])
    obstacles[:] = obst_mask.mask
    walkable_before = int((ground.mask > 0).sum())
    ground.subtract(obstacles, buffer_m=float(params['obstacle_buffer_m']))

    # ---- imagery ground cover: lawns, beds and canopy are not crossable ----
    # OSM's leisure=park / landuse=grass polygons say what the land is; the aerial
    # imagery says which part of it is pavement. Everything classified as grass or
    # tree is removed from the crossable raster, except where a mapped walkway runs
    # (paths are narrower than the graph's pixel) and except ground listed in
    # ground_cover.bypass_areas (purpose-built plazas the poster shows as open).
    gc_conf = wconf.get('ground_cover', {}) or {}
    gc_on = gc_conf.get('enabled', True) and gc_conf.get('mode', 'remove') == 'remove'
    veg = None
    cover = load_ground_cover() if gc_on else None
    ground_cover_stats = None
    if gc_on and cover is None:
        print('ground cover: no data/imagery-groundcover.json, continuing OSM-only '
              '(run scripts/imagery_groundcover.py to build it)')
    if cover is not None:
        veg = VegetationMask(cover, ground, float(params['raster_px_m']),
                             remove=gc_conf.get('remove_vegetation', ['grass', 'tree']))
        path_conf = gc_conf.get('paths', {}) or {}
        width_m = float(path_conf.get('width_m', 5.0))
        path_lines = []
        if path_conf.get('osm_ways', True):
            for el in core.get('elements', []):
                t = el.get('tags', {})
                if (el.get('type') == 'way' and el.get('geometry')
                        and t.get('highway') in ('footway', 'pedestrian', 'path', 'steps', 'living_street')):
                    path_lines.append([[p['lat'], p['lon']] for p in el['geometry']])
        base_graph = load_json(os.path.join(PUB, 'data', 'graph.json'), {'nodes': [], 'edges': []})
        if base_graph.get('nodes'):
            # Shortcut lines run node to node down the middle of a path; keep that strip.
            for e in base_graph.get('edges', []):
                if len(e) == 3:
                    path_lines.append([base_graph['nodes'][e[0]], base_graph['nodes'][e[1]]])
        if path_lines:
            veg.carve([[ground.px(la, lo) for la, lo in line] for line in path_lines], width_m)
        for b in gc_conf.get('bypass_areas', []):
            pts = np.round(np.array([ground.px(la, lo) for la, lo in b['polygon']], np.float32)).astype(np.int32)
            cv2.fillPoly(veg.mask, [pts], 0)
        before_veg = int((ground.mask > 0).sum())
        n_veg = int(((veg.mask > 0) & (ground.mask > 0)).sum())
        ground.mask[veg.mask > 0] = 0
        zoom = (cover['meta'].get('mosaic') or {}).get('zoom')
        print(f'ground cover (imagery{" z" + str(zoom) if zoom else ""}): {n_veg} m2 of grass/tree '
              f'removed from crossable ground, {before_veg} -> {int((ground.mask > 0).sum())} m2 left')
        ground_cover_stats = {
            'source': cover['meta'].get('source'),
            'mosaic': cover['meta'].get('mosaic'),
            'thresholds': cover['meta'].get('thresholds'),
            'veg_m2_in_crossable': n_veg,
            'crossable_m2_before': before_veg,
            'crossable_m2_after': int((ground.mask > 0).sum()),
        }

    # Pointy polygon slivers and stray cells are not real ground.
    ground.mask = cv2.morphologyEx(ground.mask, cv2.MORPH_OPEN,
                                   np.ones((3, 3), np.uint8))

    # App copy of the final decision: one RGBA pixel per raster cell so /walkability
    # shows exactly what the router treats as crossable (green) and what the
    # imagery took away (red). 1 m/px, ~30 KB.
    groundcover_png = os.path.join(PUB, 'data', 'groundcover.png')
    vis = np.zeros((ground.rows, ground.cols, 4), np.uint8)
    area_mask = ground.mask > 0
    if veg is not None:
        # Post-carve: a pixel the walkway buffer already cleared is pavement for
        # routing and must not be painted as "removed lawn" on the review map.
        in_area = veg.mask > 0
        if boundary.mask.any():
            in_area &= boundary.mask > 0
        vis[in_area] = (214, 86, 86, 150)                 # RGBA: grass/tree not crossable
    vis[area_mask] = (46, 160, 86, 150)                   # crossable ground
    vis[(obstacles > 0) & (ground.mask == 0)] = (120, 120, 120, 90)  # buildings/walls/water
    write_rgba_png(groundcover_png, vis)
    print('wrote', groundcover_png, f'{os.path.getsize(groundcover_png) / 1024:.0f} KB')
    walkable_after = int((ground.mask > 0).sum())
    print(f'walkable areas: {len(walk_areas)} polygons, {walkable_before} m2 before obstacles, '
          f'{walkable_after} m2 after ({100.0 * walkable_after / max(1, walkable_before):.0f}% left)')
    print(f'obstacles: {len(obst_areas)} polygons/lines ({n_lin} stroked as barriers)')

    ground.save_debug(os.path.join(DATA, '_walkable-mask.png'))

    # ---- report + app copy ------------------------------------------------
    def slim(rec):
        out = {k: v for k, v in rec.items() if v is not None and k != 'tags'}
        return out

    report = {
        'params': params,
        'campus_boundary': {'osm_way_ids': boundary_conf.get('osm_way_ids', []),
                            'polygons': boundary_polys},
        'areas': [slim(a) for a in walk_areas],
        'obstacles': [slim(o) for o in obst_areas],
        'stats': {'walkable_m2_before_obstacles': walkable_before,
                  'walkable_m2': walkable_after},
        'ground_cover': ground_cover_stats,
        'ground_mask': {'image': '/data/groundcover.png', 'bbox': params['bbox'],
                        'px_per_m': float(params['raster_px_m']),
                        'width': ground.cols, 'height': ground.rows},
    }
    with open(os.path.join(DATA, 'walkable-areas.json'), 'w') as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(PUB, 'data', 'walkable.json'), 'w') as fh:
        json.dump(report, fh, ensure_ascii=False, separators=(',', ':'))

    if '--no-graph' in sys.argv or not params['enabled']:
        print('graph untouched')
        return

    # ---- shortcut edges ---------------------------------------------------
    graph_path = os.path.join(PUB, 'data', 'graph.json')
    graph = load_json(graph_path)
    nodes = graph['nodes']
    base_edges = [e for e in graph['edges'] if len(e) == 3]   # drop old shortcuts
    hard = hard_blocker_mask(obst_areas, params['bbox'], params['raster_px_m'])
    free = GroundMask(tuple(params['bbox']), px_per_m=float(params['raster_px_m']))
    free.mask[:] = 255
    free.subtract(hard.mask, buffer_m=0.5)
    if veg is not None:
        # `end_free_m` lets a shortcut start just off a mapped area (nodes sit on
        # footway lines). It must never excuse a lawn: a cut shorter than the
        # allowance would otherwise be allowed to cross grass end to end.
        free.mask[veg.mask > 0] = 0
    # Destination approaches: only hard blockers matter here; how much lawn a leg
    # may cross is decided separately (walkable.params.final_leg_veg_m).
    access_free = GroundMask(tuple(params['bbox']), px_per_m=float(params['raster_px_m']))
    access_free.mask[:] = 255
    access_free.subtract(hard.mask, buffer_m=0.5)

    shortcuts = find_shortcuts(nodes, base_edges, ground, params, free_mask=free)

    # provenance: which walkable polygon each shortcut crosses (majority vote)
    edges_out = [[e[0], e[1], e[2]] for e in base_edges]
    rows = []
    for s in shortcuts:
        a, b = nodes[s['a']], nodes[s['b']]
        pa, pb = ground.px(*a), ground.px(*b)
        steps = max(2, int(np.hypot(pb[0] - pa[0], pb[1] - pa[1])))
        xs = np.linspace(pa[0], pb[0], steps)
        ys = np.linspace(pa[1], pb[1], steps)
        cols = np.clip(np.round(xs).astype(int), 0, ground.cols - 1)
        rws = np.clip(np.round(ys).astype(int), 0, ground.rows - 1)
        vals = index_map[rws, cols]
        vals = vals[vals > 0]
        kinds = []
        if len(vals):
            ids, counts = np.unique(vals, return_counts=True)
            for k in ids[np.argsort(-counts)][:3]:
                kinds.append(walk_areas[int(k) - 1].get('name') or walk_areas[int(k) - 1].get('kind'))
        edges_out.append([s['a'], s['b'], s['meters'], s['cost']])
        rows.append({'a': s['a'], 'b': s['b'], 'from': a, 'to': b, 'meters': s['meters'],
                     'cost': s['cost'], 'saving_m': s['saving'],
                     'connector': bool(s.get('connector')), 'crosses': kinds})

    with open(os.path.join(DATA, 'walkable-edges.json'), 'w') as fh:
        json.dump({'params': params, 'count': len(shortcuts), 'edges': rows},
                  fh, ensure_ascii=False, indent=1)
    total_cut = sum(r['meters'] for r in rows)
    print(f'shortcut edges: {len(rows)} ({total_cut:.0f} m of open-ground paths), '
          f'median saving {np.median([r["saving_m"] for r in rows]) if rows else 0:.1f} m')

    # ---- destination access nodes ----------------------------------------
    # A destination snapped to one walkway node forces the route to that node even
    # when a node on another side of the building is much better (walking past the
    # building and back). Give every destination the nodes it can be entered from.
    dest_path = os.path.join(PUB, 'data', 'destinations.json')
    dests = load_json(dest_path, [])

    radius = float(params.get('access_radius_m', 45.0))
    max_nodes = int(params.get('max_access_nodes', 6))
    n_multi = 0
    veg_allow = float(params.get('final_leg_veg_m', 0.0))
    for d in dests:
        acc = access_nodes(nodes, (d['lat'], d['lng']), access_free, radius_m=radius,
                           max_nodes=max_nodes, veg_mask=veg, veg_allow_m=veg_allow)
        d['nodes'] = acc
        best = min(acc, key=lambda a: a[1])
        d['node'], d['node_dist_m'] = best[0], best[1]
        if len(acc) > 1:
            n_multi += 1

    # ---- named entrances (doors) -----------------------------------------
    # config/overrides.json -> "entrances": building id -> named points. Each point
    # becomes a graph node linked to the walkways around it and replaces that
    # building's automatic entrances, so a route can end at the actual door.
    conf_entrances = conf.get('entrances', {})
    link_radius = float(params.get('door_link_radius_m', 60.0))
    max_links = int(params.get('max_door_links', 4))
    door_nodes = {}
    door_records = []
    for bid, doors in conf_entrances.items():
        if bid.startswith('_') or not isinstance(doors, dict):
            continue
        for label, door in doors.items():
            if not isinstance(door, dict) or 'lat' not in door or 'lng' not in door:
                continue
            pt = (float(door['lat']), float(door['lng']))
            cand = sorted(((i, haversine(pt, tuple(n))) for i, n in enumerate(nodes)
                           if haversine(pt, tuple(n)) <= link_radius), key=lambda kv: kv[1])[:max_links]
            if not cand:
                raise SystemExit(f'entrance {bid}.{label} has no walkway node within {link_radius:.0f} m')
            ok = access_free.segments_ok([pt] * len(cand), [tuple(nodes[i]) for i, _ in cand],
                                         end_trim_m=2.0)
            keep = [kv for kv, good in zip(cand, ok) if good]
            if veg is not None and keep:
                over = veg.length_along([pt] * len(keep), [tuple(nodes[i]) for i, _ in keep])
                allowed = float(params.get('door_leg_veg_m', 10.0))
                keep = [kv for kv, o in zip(keep, over) if o <= allowed]
            keep = keep or cand[:1]
            idx = len(nodes)
            nodes.append([round(pt[0], 6), round(pt[1], 6)])
            for i, dist in keep:
                edges_out.append([idx, i, round(dist, 1)])   # a door is on the walkway network
            door_nodes.setdefault(bid, []).append({'node': idx, 'label': label,
                                                   'lat': pt[0], 'lng': pt[1],
                                                   'links': [[i, round(d, 1)] for i, d in keep]})
            door_records.append({'building': bid, 'label': label, 'node': idx,
                                 'links': len(keep), 'note': door.get('note')})
    for d in dests:
        got = door_nodes.get(d.get('building_id'))
        if not got:
            continue
        d['nodes'] = [[g['node'], 0.0] for g in got]      # door nodes are the building itself
        d['door_nodes'] = [g['node'] for g in got]
        d['node'], d['node_dist_m'] = got[0]['node'], 0.0
    if door_records:
        print('named entrances: ' + ', '.join(f"{r['building']}.{r['label']} -> node {r['node']} "
                                              f"({r['links']} links)" for r in door_records))

    with open(graph_path, 'w') as fh:
        json.dump({'nodes': nodes, 'edges': edges_out, 'entrances': door_records},
                  fh, separators=(',', ':'))
    with open(dest_path, 'w') as fh:                                  # app copy
        json.dump(dests, fh, ensure_ascii=False, separators=(',', ':'))
    with open(os.path.join(DATA, 'destinations.json'), 'w') as fh:    # review copy
        json.dump(dests, fh, ensure_ascii=False, indent=1)
    print(f'destination access nodes: {n_multi}/{len(dests)} destinations have more than one way in '
          f'(radius {radius:.0f} m)')


if __name__ == '__main__':
    main()
