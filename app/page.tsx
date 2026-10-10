'use client';
import dynamic from 'next/dynamic';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { LatLng } from '../components/CampusMap';
import { buildAdjacency, shortestPath, nearestNode, distanceToRoute, pathLatLngs, haversine } from '../lib/routing.js';
import { searchDestinations } from '../lib/search.js';

const CampusMap = dynamic(() => import('../components/CampusMap'), { ssr: false });

type Dest = {
  id: string; kind?: 'building' | 'room'; name_en: string; name_he: string | null; rooms: string[];
  building_id?: string; building_en?: string; building_he?: string | null;
  lat: number; lng: number; node: number; confidence?: string; ambiguous?: boolean; flag?: string;
};
type Graph = { nodes: LatLng[]; edges: [number, number, number][] };

const REROUTE_OFF_M = 25;     // re-plan when the user is this far off the route
const MOVE_REPLAN_M = 8;      // re-plan at least every time the user moves this far

export default function Page() {
  const [dests, setDests] = useState<Dest[]>([]);
  const [graph, setGraph] = useState<Graph | null>(null);
  const [overlay, setOverlay] = useState<[LatLng, LatLng] | null>(null);
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState<Dest | null>(null);
  const [userPos, setUserPos] = useState<LatLng | null>(null);
  const [acc, setAcc] = useState<number | null>(null);
  const [route, setRoute] = useState<LatLng[] | null>(null);
  const [routeM, setRouteM] = useState<number | null>(null);
  const [tracking, setTracking] = useState(false);
  const [status, setStatus] = useState<string>('');
  const adjRef = useRef<any>(null);
  const lastPlanRef = useRef<LatLng | null>(null);
  const pathRef = useRef<number[] | null>(null);

  useEffect(() => {
    Promise.all([
      fetch('/data/destinations.json').then((r) => r.json()),
      fetch('/data/graph.json').then((r) => r.json()),
      fetch('/data/overlay.json').then((r) => r.json()),
    ]).then(([d, g, o]) => {
      setDests(d);
      setGraph(g);
      adjRef.current = buildAdjacency(g);
      setOverlay(o.bounds);
    }).catch(() => setStatus('לא ניתן לטעון את נתוני הקמפוס'));
  }, []);

  const results: Dest[] = useMemo(() => searchDestinations(dests, query, 25) as Dest[], [dests, query]);

  // plan a route from a position to the current target
  function plan(from: LatLng, dest: Dest) {
    if (!graph) return;
    const start = nearestNode(graph, from[0], from[1]);
    const r = shortestPath(adjRef.current, start.node, dest.node);
    if (!r) {
      setRoute(null);
      setRouteM(null);
      pathRef.current = null;
      setStatus('אין מסלול הליכה למיקום הזה');
      return;
    }
    pathRef.current = r.path;
    setRoute([from, ...pathLatLngs(graph, r.path), [dest.lat, dest.lng]]);
    setRouteM(r.meters ?? null);
    lastPlanRef.current = from;
    setStatus('');
  }

  // when the target or the position changes, decide whether to re-plan
  useEffect(() => {
    if (!target || !userPos || !graph) return;
    const path = pathRef.current;
    const offRoute = path ? distanceToRoute(graph, userPos[0], userPos[1], path) : Infinity;
    const movedFar = lastPlanRef.current ? haversine(lastPlanRef.current, userPos) > MOVE_REPLAN_M : true;
    if (!path || offRoute > REROUTE_OFF_M || (tracking && movedFar)) {
      if (path && offRoute > REROUTE_OFF_M) setStatus('מחוץ למסלול, מחשב מחדש');
      plan(userPos, target);
    }
  }, [userPos, target, graph, tracking]);

  // GPS tracking
  useEffect(() => {
    if (!tracking || !('geolocation' in navigator)) return;
    const id = navigator.geolocation.watchPosition(
      (p) => {
        setUserPos([p.coords.latitude, p.coords.longitude]);
        setAcc(Math.round(p.coords.accuracy));
      },
      (err) => setStatus(`שגיאת GPS: ${err.message}`),
      { enableHighAccuracy: true, maximumAge: 2000, timeout: 20000 }
    );
    return () => navigator.geolocation.clearWatch(id);
  }, [tracking]);

  function pick(d: Dest) {
    setTarget(d);
    setQuery(d.name_he || d.name_en);
    setOpen(false);
    if (!tracking && !userPos) setStatus('לחץ על המפה לקביעת המיקום שלך, או הפעל GPS');
  }

  function clearAll() {
    setTarget(null);
    setRoute(null);
    setRouteM(null);
    pathRef.current = null;
    setStatus('');
  }

  return (
    <div id="app">
      <div className="topbar">
        <input
          value={query}
          placeholder="חיפוש חדר או בניין / Search room or building"
          onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)}
          aria-label="חיפוש יעד"
        />
        <button onClick={() => setTracking((t) => !t)} aria-pressed={tracking}>
          {tracking ? 'עצור GPS' : 'הפעל GPS'}
        </button>
        {target && <button onClick={clearAll} aria-label="נקה">✕</button>}
      </div>

      {open && results.length > 0 && (
        <div className="results" role="listbox">
          {results.map((d) => (
            <div key={d.id} onClick={() => pick(d)} role="option">
              <span>
                {d.name_he || d.name_en}
                {d.kind === 'building' && d.rooms?.length ? ` · ${d.rooms.join(', ')}` : ''}
                {d.confidence === 'low' && <div className="conf-low">מיקום לא מאומת</div>}
              </span>
              <small>
                {d.kind === 'room' ? `${d.building_en} (ניווט לבניין)` : d.name_en}
              </small>
            </div>
          ))}
        </div>
      )}

      <CampusMap
        overlayBounds={overlay}
        userPos={userPos}
        route={route}
        target={target ? [target.lat, target.lng] : null}
        onMapTap={(p) => { setUserPos(p); setAcc(null); }}
      />

      <div className="panel">
        <div className="row">
          <span>
            {target ? (
              target.kind === 'room'
                ? <><b>{target.name_he || target.name_en}</b><br /><small>בניין: {target.building_he || target.building_en}</small></>
                : <b>{target.name_he || target.name_en}</b>
            ) : 'בחר יעד מהחיפוש'}
            {routeM != null && ` · ${Math.round(routeM)} מ׳ (בערך ${Math.max(1, Math.round(routeM / 80))} דק׳)`}
          </span>
          <button onClick={() => userPos && target && plan(userPos, target)} disabled={!userPos || !target}>
            חשב מחדש
          </button>
        </div>
        {status && <div className="warn">{status}</div>}
        {!status && userPos && (
          <div className="warn">
            מיקום: {userPos[0].toFixed(5)}, {userPos[1].toFixed(5)}{acc != null ? ` · דיוק ±${acc} מ׳` : ' (נקבע ידנית)'}
          </div>
        )}
        {target && (
          <div className="warn">
            <a href={`https://www.google.com/maps/dir/?api=1&destination=${target.lat},${target.lng}&travelmode=walking`} target="_blank" rel="noopener noreferrer">פתח בניווט של Google Maps</a>
          </div>
        )}
        {target?.ambiguous && <div className="warn">שים לב: מיקום היעד מוערך, ייתכן שאינו מדויק</div>}
        {target?.flag && <div className="warn">שים לב: היעד רחוק מהשביל הקרוב ({target.flag})</div>}
      </div>
    </div>
  );
}
