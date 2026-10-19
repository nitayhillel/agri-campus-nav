'use client';
// Review and digitise walkable ground.
//
// Dev tool, not part of the navigator: open /walkability, look at the campus on
// the Esri World Imagery basemap (reachable from the browser, not from the
// offline data pipeline), check what the pipeline currently treats as walkable
// cut-across ground, and trace corrections you can paste into
// config/overrides.json (walkable.include_areas / walkable.extra_obstacles).
import { useEffect, useRef, useState } from 'react';
import 'leaflet/dist/leaflet.css';

type LatLng = [number, number];
type Shape = { name: string; kind: string; source: string; polygon: LatLng[]; note?: string };
type Shortcut = { meters: number; saving_m: number; from: LatLng; to: LatLng; crosses: string[] };

const IMAGERY = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
const STREET = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';

export default function Walkability() {
  const div = useRef<HTMLDivElement>(null);
  const L = useRef<any>(null);
  const map = useRef<any>(null);
  const base = useRef<any>(null);
  const draftLayer = useRef<any>(null);
  const [ready, setReady] = useState(false);
  const [mode, setMode] = useState<'walkable' | 'obstacle' | null>(null);
  const [draft, setDraft] = useState<LatLng[]>([]);
  const [name, setName] = useState('');
  const [kind, setKind] = useState('lawn');
  const [shapes, setShapes] = useState<Shape[]>([]);
  const [info, setInfo] = useState<{ areas: number; m2: number; obstacles: number; shortcuts: number } | null>(null);
  const [cover, setCover] = useState<{ source?: string; mosaic?: { zoom?: number }; veg_m2_in_crossable: number; crossable_m2_before: number; crossable_m2_after: number } | null>(null);
  const modeRef = useRef<typeof mode>(null);
  modeRef.current = mode;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const leaflet = (await import('leaflet')).default;
      if (cancelled || !div.current || map.current) return;
      L.current = leaflet;
      const m = leaflet.map(div.current, { zoomControl: true }).setView([31.9053, 34.8030], 17);
      base.current = leaflet.tileLayer(IMAGERY, {
        maxZoom: 20, maxNativeZoom: 19,
        attribution: 'Imagery &copy; Esri, Vantor/Vivid Advanced',
      }).addTo(m);
      draftLayer.current = leaflet.layerGroup().addTo(m);
      // /walkability?focus=31.9066,34.8045&z=19 centres on a spot; useful for
      // "is this the lawn you mean?" questions.
      const q = new URLSearchParams(window.location.search);
      const focus = q.get('focus');
      if (focus) {
        const [lat, lng] = focus.split(',').map(Number);
        if (Number.isFinite(lat) && Number.isFinite(lng)) {
          m.setView([lat, lng], Number(q.get('z')) || 19);
        }
      }
      m.on('click', (e: any) => {
        if (!modeRef.current) return;
        setDraft((d) => [...d, [Number(e.latlng.lat.toFixed(7)), Number(e.latlng.lng.toFixed(7))]]);
      });
      map.current = m;
      setReady(true);
    })();
    return () => { cancelled = true; };
  }, []);

  // pipeline output: what is already walkable, and the shortcuts it produced
  useEffect(() => {
    if (!ready) return;
    const Lf = L.current, m = map.current;
    Promise.all([
      fetch('/data/walkable.json').then((r) => r.json()).catch(() => null),
      fetch('/data/graph.json').then((r) => r.json()).catch(() => null),
    ]).then(([w, g]) => {
      if (w) {
        // Ground-cover raster: exactly what the router treats as crossable
        // (green) and what the aerial imagery took away (red). One pixel per
        // metre, reprojected by Leaflet as a simple image overlay.
        const gm = w.ground_mask;
        if (gm?.image) {
          const [s, west, n, east] = gm.bbox;      // [south, west, north, east]
          Lf.imageOverlay(gm.image, [[s, west], [n, east]], { opacity: 0.75, interactive: false })
            .addTo(m);
        }
        for (const a of w.areas || []) {
          Lf.polygon(a.polygon, { color: '#1f7a1f', weight: 1, fillColor: '#4caf50', fillOpacity: 0.25, interactive: false }).addTo(m);
        }
        for (const o of w.obstacles || []) {
          const ring = o.polygon || o.line;
          if (ring) Lf.polygon(ring, { color: '#b00020', weight: 1, dashArray: '3,3', fill: !!o.polygon, fillOpacity: 0.15, interactive: false }).addTo(m);
        }
        for (const p of w.campus_boundary?.polygons || []) {
          Lf.polygon(p, { color: '#ffb300', weight: 2, dashArray: '8,6', fill: false, interactive: false }).addTo(m);
        }
      }
      // optional draft produced from aerial imagery by scripts/imagery_classify.py
      fetch('/data/imagery-draft.json').then((r) => (r.ok ? r.json() : null)).catch(() => null).then((d) => {
        if (!d) return;
        for (const a of d.areas || []) {
          Lf.polygon(a.polygon, { color: '#00bcd4', weight: 2, dashArray: '6,4', fillColor: '#00bcd4', fillOpacity: 0.12, interactive: false })
            .bindTooltip(`${a.kind || 'draft'} · ${a.area_m2 || '?'} m²`, { sticky: true }).addTo(m);
        }
      });
      let shortcuts = 0;
      if (g) {
        for (const e of g.edges) {
          if (e.length > 3) {
            shortcuts += 1;
            Lf.polyline([g.nodes[e[0]], g.nodes[e[1]]], { color: '#1565ff', weight: 2, interactive: false }).addTo(m);
            Lf.circleMarker(g.nodes[e[0]], { radius: 2, color: '#1565ff', interactive: false }).addTo(m);
          }
        }
      }
      setInfo({
        areas: (w?.areas || []).length,
        m2: Math.round(w?.stats?.walkable_m2 || 0),
        obstacles: (w?.obstacles || []).length,
        shortcuts,
      });
      setCover(w?.ground_cover || null);
    });
  }, [ready]);

  // redraw the polygon being traced
  useEffect(() => {
    if (!ready) return;
    const Lf = L.current;
    draftLayer.current.clearLayers();
    if (draft.length) {
      Lf.polygon(draft, { color: mode === 'obstacle' ? '#b00020' : '#0a7', weight: 2, fillOpacity: 0.3 }).addTo(draftLayer.current);
      for (const p of draft) Lf.circleMarker(p, { radius: 3 }).addTo(draftLayer.current);
    }
  }, [draft, ready, mode]);

  function finish() {
    if (draft.length < 3 || !mode) return;
    const shape: Shape = {
      name: name || `${mode === 'obstacle' ? 'obstacle' : 'area'} ${shapes.length + 1}`,
      kind: mode === 'obstacle' ? kind : kind,
      source: 'user',
      polygon: [...draft, draft[0]],
    };
    setShapes((s) => [...s, shape]);
    setDraft([]);
    setName('');
  }

  const json = JSON.stringify(
    {
      walkable: { include_areas: shapes.filter((s) => s.kind !== 'obstacle') },
      obstacles: shapes.filter((s) => s.kind === 'obstacle'),
    },
    null,
    1,
  );

  return (
    <div style={{ position: 'fixed', inset: 0, display: 'flex' }}>
      <div ref={div} style={{ flex: 1, minWidth: 0 }} />
      <div style={{ width: 340, padding: 12, overflow: 'auto', background: '#0f1a12', color: '#e8f0e8', font: '13px/1.5 system-ui, sans-serif' }}>
        <h1 style={{ fontSize: 16, margin: '0 0 6px' }}>Walkability review</h1>
        <p style={{ opacity: 0.8, margin: '0 0 10px' }}>
          Green = walkable cut-across ground the router may use. Red dashed = obstacles. Blue = shortcut edges.
          The tinted raster is the ground-cover decision: green = crossable, red = grass/tree removed after
          checking the aerial imagery, grey = buildings and other obstacles.
          Basemap: Esri World Imagery (this page loads it from your browser; the data pipeline cannot).
        </p>
        {info && (
          <p style={{ opacity: 0.8 }}>
            {info.areas} areas · {info.m2.toLocaleString()} m² walkable · {info.obstacles} obstacles · {info.shortcuts} shortcuts
          </p>
        )}
        {cover && (
          <p style={{ opacity: 0.8 }}>
            Ground cover from {cover.source}, z{cover.mosaic?.zoom}: {cover.veg_m2_in_crossable.toLocaleString()} m²
            of grass/tree removed from crossable ground ({cover.crossable_m2_before.toLocaleString()} →{' '}
            {cover.crossable_m2_after.toLocaleString()} m²).
          </p>
        )}

        <div style={{ margin: '10px 0' }}>
          <button onClick={() => base.current.setUrl(base.current._url.includes('Imagery') ? STREET : IMAGERY)}>
            Switch basemap (imagery / street)
          </button>
        </div>

        <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
          <button onClick={() => { setMode('walkable'); setKind('lawn'); setDraft([]); }} style={{ fontWeight: mode === 'walkable' ? 700 : 400 }}>
            + Add walkable area
          </button>
          <button onClick={() => { setMode('obstacle'); setKind('obstacle'); setDraft([]); }} style={{ fontWeight: mode === 'obstacle' ? 700 : 400 }}>
            + Add obstacle
          </button>
        </div>

        {mode && (
          <div style={{ border: '1px solid #3a5', borderRadius: 6, padding: 8 }}>
            <div>
              Mode: <b>{mode}</b> — click the map to place corners ({draft.length} placed).
            </div>
            {mode === 'walkable' && (
              <label>
                kind:{' '}
                <select value={kind} onChange={(e) => setKind(e.target.value)}>
                  <option value="lawn">lawn</option>
                  <option value="paved-area">paved plaza</option>
                  <option value="open-ground">other open ground</option>
                </select>
              </label>
            )}
            <div style={{ marginTop: 6 }}>
              <input placeholder="name (e.g. Koret Plaza lawn)" value={name} onChange={(e) => setName(e.target.value)} style={{ width: '100%' }} />
            </div>
            <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
              <button onClick={finish} disabled={draft.length < 3}>Close polygon</button>
              <button onClick={() => setDraft((d) => d.slice(0, -1))} disabled={!draft.length}>Undo point</button>
              <button onClick={() => setDraft([])} disabled={!draft.length}>Clear</button>
            </div>
          </div>
        )}

        {shapes.length > 0 && (
          <>
            <h2 style={{ fontSize: 14, margin: '12px 0 4px' }}>Traced ({shapes.length})</h2>
            <ul style={{ paddingLeft: 16, margin: 0 }}>
              {shapes.map((s, i) => (
                <li key={i}>
                  <b>{s.kind}</b> {s.name} ({s.polygon.length - 1} pts){' '}
                  <button onClick={() => setShapes((all) => all.filter((_, k) => k !== i))}>×</button>
                </li>
              ))}
            </ul>
            <p style={{ opacity: 0.8 }}>
              Paste into config/overrides.json → walkable.include_areas (walkable shapes) and
              walkable.extra_obstacles (obstacles), then run <code>npm run data:build</code>.
            </p>
            <textarea readOnly value={json} style={{ width: '100%', height: 200, font: '11px monospace', background: '#08120b', color: '#dbe' }} />
            <button onClick={() => navigator.clipboard?.writeText(json)}>Copy JSON</button>
          </>
        )}
      </div>
    </div>
  );
}
