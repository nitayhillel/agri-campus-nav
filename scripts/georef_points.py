#!/usr/bin/env python3
"""Georeference the poster to OSM by registering building centroids (RANSAC).

SIFT failed on the line-drawing poster (degenerate fits), so this uses:
  - poster side : centroids of colored building fills on the English-aligned map
                  (data/eng-buildings.json, poster px, 2336x1652 Hebrew space)
  - OSM side    : centroids of campus building footprints (east/north meters)
Model: similarity (scale, rotation, translation), poster px -> meters (east, north).
RANSAC over 2-point samples, then least-squares refinement on inliers.

Manual override: config/overrides.json -> "georef.control_points", a list of
  {"poster": [x, y], "lat": .., "lng": ..}. If at least 3 points are given,
  they REPLACE the automatic fit (least-squares similarity).

Output: data/georef.json  (affine poster px -> lat/lng, residual stats, method)
"""
import os, json, math
import numpy as np
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
DATA = os.path.join(ROOT, 'data')
CONF = os.path.join(ROOT, 'config', 'overrides.json')

LAT0, LON0 = 31.9065, 34.8065
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(LAT0))
BBOX = (31.8990, 34.7980, 31.9140, 34.8150)
RNG = np.random.default_rng(7)


def ll_to_m(lat, lon):
    return np.array([(lon - LON0) * M_LON, (lat - LAT0) * M_LAT])


def m_to_ll(e, n):
    return LAT0 + n / M_LAT, LON0 + e / M_LON


# ---------- OSM building centroids ----------
core = json.load(open(os.path.join(DATA, 'osm-campus-core.json')))
osm_pts = []
for e in core['elements']:
    t = e.get('tags', {})
    if e['type'] != 'way' or not t.get('building') or not e.get('geometry'):
        continue
    lat = np.mean([p['lat'] for p in e['geometry']])
    lon = np.mean([p['lon'] for p in e['geometry']])
    if not (BBOX[0] <= lat <= BBOX[2] and BBOX[1] <= lon <= BBOX[3]):
        continue
    osm_pts.append(ll_to_m(lat, lon))
osm_pts = np.array(osm_pts)
# Preferred reference: the faculty's own KML placemarks (data/faculty-places.json).
# Falls back to OSM building centroids if the file is missing.
kml_path = os.path.join(DATA, 'faculty-places.json')
if os.path.exists(kml_path):
    kml = json.load(open(kml_path))
    osm_pts = np.array([ll_to_m(p['lat'], p['lng']) for p in kml])
    print('reference: faculty KML placemarks:', len(osm_pts))
else:
    print('reference: OSM building centroids:', len(osm_pts))
tree = cKDTree(osm_pts)

# ---------- poster building centroids ----------
pb = json.load(open(os.path.join(DATA, 'eng-buildings.json')))
# pixel y grows downward while north grows upward: the pixel->map mapping is a
# reflection, which a rotation-only similarity cannot represent. Flip y first.
poster_pts = np.array([[b['cx'], -b['cy']] for b in pb if b['area'] >= 900])
print('poster building centroids:', len(poster_pts))


def sim_from_2pt(p1, p2, q1, q2):
    """Similarity (a, b, tx, ty) with q = [[a,-b],[b,a]] p + t (complex form)."""
    z1 = complex(*p1)
    z2 = complex(*p2)
    w1 = complex(*q1)
    w2 = complex(*q2)
    if abs(z2 - z1) < 1e-6:
        return None
    a_c = (w2 - w1) / (z2 - z1)
    t_c = w1 - a_c * z1
    return a_c.real, a_c.imag, t_c.real, t_c.imag


def apply(T, P):
    a, b, tx, ty = T
    return np.stack([a * P[:, 0] - b * P[:, 1] + tx, b * P[:, 0] + a * P[:, 1] + ty], 1)


def score(T, thr=12.0):
    Q = apply(T, poster_pts)
    d, _ = tree.query(Q)
    return int((d < thr).sum()), d


# The poster is NORTH-UP (north arrow at top right), so the only unknowns are a
# scale and a translation: east = s*x + tx, north = -s*y + ty (y is pixel-down).
# An unconstrained similarity search found a 90-degree-rotated false fit, so we
# search over (scale, translation) only, with a grid over scale and a vote over
# translations (every poster centroid x every reference point).
THR = 12.0
PX = poster_pts  # already (x, -y)
best_n, best_T = 0, None
for sc in np.arange(0.40, 0.70, 0.002):
    # candidate translations from every pair (poster centroid, reference point)
    tr = (osm_pts[None, :, :] - sc * PX[:, None, :]).reshape(-1, 2)   # (P*R, 2)
    Qs = sc * PX[None, :, :] + tr[:, None, :]                          # (P*R, P, 2)
    d, _ = tree.query(Qs.reshape(-1, 2))
    n_in = (d.reshape(len(tr), len(PX)) < THR).sum(1)
    k = int(np.argmax(n_in))
    if n_in[k] > best_n:
        best_n, best_T = int(n_in[k]), (float(sc), tr[k])
if best_T is None:
    raise SystemExit('no north-up model found')
sc0, t0 = best_T
# least-squares refinement of (scale, tx, ty) on inliers
for _ in range(5):
    Qp = sc0 * PX + t0
    dd, idx = tree.query(Qp)
    m = dd < THR
    if m.sum() < 3:
        break
    P_ = PX[m]; R_ = osm_pts[idx[m]]
    A = np.zeros((2 * m.sum(), 3)); y = np.zeros(2 * m.sum())
    A[0::2, 0] = P_[:, 0]; A[0::2, 1] = 1; y[0::2] = R_[:, 0]
    A[1::2, 0] = P_[:, 1]; A[1::2, 2] = 1; y[1::2] = R_[:, 1]
    sol, *_ = np.linalg.lstsq(A, y, rcond=None)
    sc0, t0 = float(sol[0]), np.array([sol[1], sol[2]])
Qp = sc0 * PX + t0
d, _ = tree.query(Qp)
n_in = int((d < THR).sum())
print(f'north-up fit: inliers(12m)={n_in}/{len(PX)}  median resid={np.median(d):.2f} m  scale={sc0:.4f} m/px')
# express as the similarity (a, b, tx, ty) used below: a = s, b = 0 (no rotation)
T = (sc0, 0.0, float(t0[0]), float(t0[1]))
scale_m_per_px = sc0

# ---------- manual overrides ----------
method = 'northup-fit-kml'
conf = json.load(open(CONF)) if os.path.exists(CONF) else {}
cps = (conf.get('georef') or {}).get('control_points') or []
if len(cps) >= 3:
    P = np.array([c['poster'] for c in cps], float)
    Q = np.array([ll_to_m(c['lat'], c['lng']) for c in cps])
    zP = P[:, 0] + 1j * P[:, 1]
    zQ = Q[:, 0] + 1j * Q[:, 1]
    A = np.stack([zP, np.ones_like(zP)], 1)
    sol, *_ = np.linalg.lstsq(A, zQ, rcond=None)
    a_c, t_c = sol
    T = (a_c.real, a_c.imag, t_c.real, t_c.imag)
    method = f'manual-control-points({len(cps)})'
    print('using manual control points:', len(cps))

# affine poster px -> lat/lng (linear in px)
a, b, tx, ty = T
# east = a x - b y + tx ; north = b x + a y + ty  -> lng/lat
# lng = LON0 + east/M_LON ; lat = LAT0 + north/M_LAT
# model input is (x, -y) (flipped), so with y_px: east = a x + b y + tx, north = b x - a y + ty
M = np.array([
    [a / M_LON, b / M_LON, LON0 + tx / M_LON],    # lng
    [b / M_LAT, -a / M_LAT, LAT0 + ty / M_LAT],   # lat
])
# poster px -> lng/lat as {lng, lat} = M @ [x, y, 1]
def px_to_ll(x, y):
    v = M @ np.array([x, y, 1.0])
    return float(v[1]), float(v[0])  # lat, lng

# residuals vs OSM (auto) for reporting
Q = apply(T, poster_pts)
dd, _ = tree.query(Q)
out = {
    'method': method,
    'poster_size': [2336, 1652],
    'affine_px_to_lnglat': M.tolist(),
    'fields': 'lng = M[0] . [x,y,1] ; lat = M[1] . [x,y,1]',
    'similarity_px_to_m': list(T),
    'scale_m_per_px': scale_m_per_px,
    'inliers_12m': int(n_in),
    'poster_centroids': int(len(poster_pts)),
    'median_residual_m': float(np.median(dd)),
    'lat0': LAT0, 'lon0': LON0,
}
# sanity-check the stored matrix against px_to_ll
lat_t, lng_t = px_to_ll(1000, 800)
lat_c, lng_c = m_to_ll(*apply(T, np.array([[1000.0, -800.0]]))[0])
assert abs(lat_t - lat_c) < 1e-6 and abs(lng_t - lng_c) < 1e-6, (lat_t, lat_c, lng_t, lng_c)
json.dump(out, open(os.path.join(DATA, 'georef.json'), 'w'), indent=1)
print('wrote data/georef.json  method=', method)
print('poster center (1168,826) ->', px_to_ll(1168, 826))
