#!/usr/bin/env python3
"""Verify the Hebrew and English posters share the same layout, fit a
similarity transform between them from matched colored-component centroids,
and warp the ORIGINAL English image (1000x707) into Hebrew-poster pixel space
in a single resample.

Outputs:
  data/layout-match.json
  data/map-eng-2015-aligned.png   English poster aligned to the Hebrew poster
  data/layout-diff.png            visualization (magenta=heb, cyan=eng, blue=both)
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import cv2
from PIL import Image
from poster_common import load, colored_mask, solid_components, find_legend_right

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')

im_h, arr_h, W, H = load(os.path.join(DATA, 'map-heb-2015.png'))
im_e, arr_e, W2, H2 = load(os.path.join(DATA, 'map-eng-2015.png'))
print('heb:', W, H, ' eng(orig):', W2, H2)


def components_in(arr, x0, y0, x1, y1, min_area=300):
    sub = arr[y0:y1, x0:x1]
    comps = solid_components(colored_mask(sub), min_area=min_area)
    for c in comps:
        c['x'] += x0
        c['y'] += y0
        c['x1'] += x0
        c['y1'] += y0
        c['cx'] += x0
        c['cy'] += y0
    return comps, sub


def color_of(region, comp, ox, oy):
    x0 = max(0, int(comp['x']) - ox + 3)
    x1 = min(region.shape[1], int(comp['x1']) - ox - 3)
    y0 = max(0, int(comp['y']) - oy + 3)
    y1 = min(region.shape[0], int(comp['y1']) - oy - 3)
    if x1 <= x0 or y1 <= y0:
        return None
    sub = region[y0:y1, x0:x1]
    m = colored_mask(sub)
    if m.sum() < 10:
        return None
    return [int(v) for v in np.median(sub[m > 0], axis=0)]


def match_components(comps_a, comps_b):
    """Match comps_a -> comps_b by centroid+color proximity.
    Returns pairs ((a_pt), (b_pt), dpos, dcol)."""
    pairs = []
    used = set()
    for ca in comps_a:
        best = None
        for j, cb in enumerate(comps_b):
            if j in used:
                continue
            dpos = ((ca['cx'] - cb['cx']) ** 2 + (ca['cy'] - cb['cy']) ** 2) ** 0.5
            dcol = 999
            if ca['color'] and cb['color']:
                dcol = sum((x - y) ** 2 for x, y in zip(ca['color'], cb['color'])) ** 0.5
            score = dpos + dcol
            if best is None or score < best[0]:
                best = (score, j, dpos, dcol)
        if best and best[2] < 50 and best[3] < 70:
            used.add(best[1])
            pairs.append(((ca['cx'], ca['cy']),
                          (comps_b[best[1]]['cx'], comps_b[best[1]]['cy']),
                          best[2], best[3]))
    return pairs


# upscale eng to heb size for component comparison
im_e_big = im_e.resize((W, H), Image.LANCZOS)
arr_e_big = np.asarray(im_e_big)

lr_h = find_legend_right(arr_h, W, H)
lr_e = find_legend_right(arr_e_big, W, H)
print('legend_right heb:', lr_h, 'eng:', lr_e)
lr = max(lr_h, lr_e)

# ---- map region ----
map_x0 = lr + 30
y0, y1 = int(H * 0.05), int(H * 0.97)
comps_h, region_h = components_in(arr_h, map_x0, y0, W, y1)
comps_e, region_e = components_in(arr_e_big, map_x0, y0, W, y1)
for c in comps_h:
    c['color'] = color_of(region_h, c, map_x0, y0)
for c in comps_e:
    c['color'] = color_of(region_e, c, map_x0, y0)
print('map components: heb', len(comps_h), 'eng', len(comps_e))
map_pairs = match_components(comps_h, comps_e)   # (heb_pt, eng_pt)
print(f'map matched: {len(map_pairs)}/{len(comps_h)}')

# ---- legend panel ----
ly0 = int(H * 0.06)
comps_lh, region_lh = components_in(arr_h, 0, ly0, lr + 3, H, min_area=500)
comps_le, region_le = components_in(arr_e_big, 0, ly0, lr + 3, H, min_area=500)
for c in comps_lh:
    c['color'] = color_of(region_lh, c, 0, ly0)
for c in comps_le:
    c['color'] = color_of(region_le, c, 0, ly0)
print('legend components: heb', len(comps_lh), 'eng', len(comps_le))
legend_pairs = match_components(comps_lh, comps_le)
print(f'legend matched: {len(legend_pairs)}/{len(comps_lh)}')

all_pairs = map_pairs + legend_pairs
print(f'total pairs: {len(all_pairs)}')
if all_pairs:
    dps = [p[2] for p in all_pairs]
    print(f'raw match distance: mean {np.mean(dps):.1f}px max {np.max(dps):.1f}px')


def fit_similarity(src_pts, dst_pts):
    """Fit dst ~= s*R*src + t (Kabsch/Procrustes with scale)."""
    src = np.array(src_pts, float)
    dst = np.array(dst_pts, float)
    ms = src.mean(0)
    md = dst.mean(0)
    Hm = (src - ms).T @ (dst - md)
    U, S, Vt = np.linalg.svd(Hm)
    R = Vt.T @ U.T
    if np.linalg.det(R) < 0:
        Vt[-1] *= -1
        R = Vt.T @ U.T
    var = ((src - ms) ** 2).sum()          # no /n: H is unnormalized
    s = S.sum() / var if var > 0 else 1.0
    t = md - s * R @ ms
    pred = (s * R @ src.T).T + t
    resid = np.linalg.norm(pred - dst, axis=1)
    return s, R, t, resid


fit_info = None
if len(all_pairs) >= 6:
    heb_pts = [p[0] for p in all_pairs]
    eng_pts = [p[1] for p in all_pairs]
    # fit eng = s*R*heb + t, with outlier rejection
    for _ in range(3):
        s, R, t, resid = fit_similarity(heb_pts, eng_pts)
        med = np.median(resid)
        keep = resid <= max(3 * med, 10)
        if keep.all() or keep.sum() < 6:
            break
        heb_pts = [p for p, k in zip(heb_pts, keep) if k]
        eng_pts = [p for p, k in zip(eng_pts, keep) if k]
    print(f'fit eng=s*R*heb+t: scale={s:.5f} residual mean={resid.mean():.2f}px '
          f'max={resid.max():.2f}px (kept {len(heb_pts)}/{len(all_pairs)} pairs)')
    # invert: heb = (1/s) R^T (eng - t)
    M_heb_eng = R.T / s
    t_heb_eng = -(R.T @ t) / s
    # compose with eng_orig -> eng_big upscale (single resample)
    sx, sy = W / W2, H / H2
    M_total = M_heb_eng @ np.diag([sx, sy])   # eng_orig -> heb linear
    t_total = t_heb_eng                      # eng_orig -> heb offset
    # warp: output(heb px) samples input(eng_orig px) at M_total^{-1}(heb - t_total)
    Minv = np.linalg.inv(M_total)
    c_off = -(Minv @ t_total)
    coeffs = (Minv[0, 0], Minv[0, 1], c_off[0], Minv[1, 0], Minv[1, 1], c_off[1])
    aligned = im_e.transform((W, H), Image.AFFINE, coeffs, resample=Image.BICUBIC)
    aligned.save(os.path.join(DATA, 'map-eng-2015-aligned.png'))
    print('saved map-eng-2015-aligned.png (English poster in Hebrew pixel space)')
    # sanity: map eng_orig corners into heb space
    for corner in [(0, 0), (W2, 0), (0, H2), (W2, H2)]:
        v = M_total @ np.array(corner, float) + t_total
        print(f'   eng corner {corner} -> heb ({v[0]:.0f}, {v[1]:.0f})')
    fit_info = {'scale_heb_to_eng': float(s), 'resid_mean': float(resid.mean()),
                'resid_max': float(resid.max()), 'pairs': len(heb_pts),
                'M_total': M_total.tolist(), 't_total': t_total.tolist()}
else:
    print('not enough pairs to fit; skipping warp')

# ---- visualization ----
mh = colored_mask(arr_h)
me = colored_mask(arr_e_big)
vis = np.full((H, W, 3), 255, np.uint8)
vis[mh > 0] = [255, 0, 255]
vis[me > 0] = [0, 255, 255]
vis[(mh > 0) & (me > 0)] = [255, 0, 0]
Image.fromarray(vis).save(os.path.join(DATA, 'layout-diff.png'))
print('saved layout-diff.png (magenta=heb only, cyan=eng only, blue=both)')

json.dump({'map_pairs': len(map_pairs), 'legend_pairs': len(legend_pairs),
           'fit': fit_info,
           'map_heb': len(comps_h), 'map_eng': len(comps_e),
           'legend_heb': len(comps_lh), 'legend_eng': len(comps_le)},
          open(os.path.join(DATA, 'layout-match.json'), 'w'), indent=1)
print('done')
