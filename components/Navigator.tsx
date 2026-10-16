'use client';
import dynamic from 'next/dynamic';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { LatLng, LocateSignal } from './CampusMap';
import { buildAdjacency, shortestPathVia, nearestNodes, distanceToRoute, pathLatLngs, haversine } from '../lib/routing.js';
import { searchDestinations } from '../lib/search.js';
import { STRINGS, initialLocale, saveLocale } from '../lib/i18n.js';

const CampusMap = dynamic(() => import('./CampusMap'), { ssr: false });

type Dest = {
  id: string; kind?: 'building' | 'room'; name_en: string; name_he: string | null; rooms: string[];
  building_id?: string; building_en?: string; building_he?: string | null;
  lat: number; lng: number; node: number; confidence?: string; ambiguous?: boolean; flag?: string;
  // Named entrances (doors) from config/overrides.json -> "entrances". When present
  // these are the only ways in, and a route ends at the door it used.
  door_nodes?: number[];
  // Walkway nodes this destination can be entered from, with the straight walk from
  // the node to the building ([[node, meters], ...], closest first). Built by
  // scripts/build_walkable.py; `node` alone forces a route to one side of a building.
  nodes?: [number, number][];
};
type Graph = { nodes: LatLng[]; edges: [number, number, number][] };
// Status messages are stored as keys (+ optional arg) so they re-render in the
// active language instead of freezing in whatever language was active when set.
type Status = { key: 'dataLoadFail' | 'noRoute' | 'offRoute' | 'tapToLocate' | 'gpsToLocate' | 'gpsError'; arg?: string } | null;

const REROUTE_OFF_M = 25;     // re-plan when the user is this far off the route
const MOVE_REPLAN_M = 8;      // re-plan at least every time the user moves this far
const ORIGIN_ACCESS_M = 30;   // walkway nodes this close to the user are all considered
const ORIGIN_MAX_NODES = 3;

export default function Navigator({ tapToSet = false }: { tapToSet?: boolean }) {
  // 'he' matches the SSR HTML (see layout.tsx); the mount effect below applies
  // a remembered manual choice without a hydration mismatch.
  const [locale, setLocale] = useState<'he' | 'en'>('he');
  const t = STRINGS[locale];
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
  const [status, setStatus] = useState<Status>(null);
  const [locateSignal, setLocateSignal] = useState<LocateSignal>(null);
  // where the destination pin sits: the door the current route uses, or the
  // building point when no route is planned yet
  const [pin, setPin] = useState<LatLng | null>(null);
  const locateTick = useRef(0);
  const centerOnFixRef = useRef(false);
  const adjRef = useRef<any>(null);
  const lastPlanRef = useRef<LatLng | null>(null);
  const pathRef = useRef<number[] | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  // default language: Hebrew, unless the user manually chose otherwise before
  useEffect(() => { setLocale(initialLocale()); }, []);
  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = locale === 'he' ? 'rtl' : 'ltr';
  }, [locale]);

  function setLang(l: 'he' | 'en') {
    saveLocale(l);
    setLocale(l);
  }

  // locale-aware display names (fall back to whichever language exists)
  const dname = (d: Dest): string =>
    (locale === 'he' ? d.name_he || d.name_en : d.name_en || d.name_he) ?? '';
  const bname = (d: Dest) =>
    (locale === 'he' ? d.building_he || d.building_en : d.building_en || d.building_he) || '';

  const statusText = !status ? '' : status.key === 'gpsError' ? t.gpsError(status.arg ?? '') : t[status.key];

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
    }).catch(() => setStatus({ key: 'dataLoadFail' }));
  }, []);

  const results: Dest[] = useMemo(() => searchDestinations(dests, query, 25) as Dest[], [dests, query]);

  // plan a route from a position to the current target
  function plan(from: LatLng, dest: Dest) {
    if (!graph) return;
    // Enter and leave the walkway network at whichever nodes are cheapest overall,
    // not at the single closest node: otherwise a route walks past a building to
    // reach the one node it is pinned to and then comes back.
    const sources = nearestNodes(graph, from[0], from[1], ORIGIN_ACCESS_M, ORIGIN_MAX_NODES);
    const targets: [number, number][] = dest.nodes?.length ? dest.nodes : [[dest.node, 0]];
    const r = shortestPathVia(adjRef.current, sources, targets);
    if (!r) {
      setRoute(null);
      setRouteM(null);
      pathRef.current = null;
      setStatus({ key: 'noRoute' });
      return;
    }
    pathRef.current = r.path;
    const pts = pathLatLngs(graph, r.path);
    const endNode = r.path[r.path.length - 1];
    const atDoor = (dest.door_nodes ?? []).includes(endNode);
    // A route that ends at a named door stops there: no fabricated leg back
    // through the building wall, and the pin marks the door.
    setRoute(atDoor ? [from, ...pts] : [from, ...pts, [dest.lat, dest.lng]]);
    setPin(atDoor ? pts[pts.length - 1] : null);
    setRouteM(r.meters ?? null);
    lastPlanRef.current = from;
    setStatus(null);
  }

  // when the target or the position changes, decide whether to re-plan
  useEffect(() => {
    if (!target || !userPos || !graph) return;
    const path = pathRef.current;
    const offRoute = path ? distanceToRoute(graph, userPos[0], userPos[1], path) : Infinity;
    const movedFar = lastPlanRef.current ? haversine(lastPlanRef.current, userPos) > MOVE_REPLAN_M : true;
    if (!path || offRoute > REROUTE_OFF_M || (tracking && movedFar)) {
      if (path && offRoute > REROUTE_OFF_M) setStatus({ key: 'offRoute' });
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
      (err) => setStatus({ key: 'gpsError', arg: err.message }),
      { enableHighAccuracy: true, maximumAge: 2000, timeout: 20000 }
    );
    return () => navigator.geolocation.clearWatch(id);
  }, [tracking]);

  // "locate me": enable GPS (asks permission on first use) and fly to the fix
  function locate() {
    if (!tracking) setTracking(true);
    if (userPos) {
      locateTick.current += 1;
      setLocateSignal({ center: userPos, minZoom: 18, tick: locateTick.current });
    } else {
      centerOnFixRef.current = true;
    }
  }

  // first fix after tapping locate: center on it
  useEffect(() => {
    if (userPos && centerOnFixRef.current) {
      centerOnFixRef.current = false;
      locateTick.current += 1;
      setLocateSignal({ center: userPos, minZoom: 18, tick: locateTick.current });
    }
  }, [userPos]);

  // Back gesture cancels a selection: picking a destination pushes one history
  // entry; popping it (back button / swipe) clears the selection and route.
  useEffect(() => {
    const onPop = () => clearSelection();
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  // keep the locate button floating just above the (variable-height) panel
  useEffect(() => {
    const el = panelRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => document.documentElement.style.setProperty('--panel-h', `${el.offsetHeight}px`));
    ro.observe(el);
    return () => ro.disconnect();
  }, [target]);

  function pick(d: Dest) {
    if (window.history.state?.campusDest) window.history.replaceState({ campusDest: true }, '');
    else window.history.pushState({ campusDest: true }, '');
    setTarget(d);
    setQuery(dname(d));
    setOpen(false);
    // How to get a position: the app is GPS-only; the /click page also accepts a tap
    // on the map (handy on a desktop, where there is no usable fix).
    if (!tracking && !userPos) setStatus({ key: tapToSet ? 'tapToLocate' : 'gpsToLocate' });
  }

  // X button: go back through our history entry (popstate clears), so the
  // back stack stays consistent; otherwise clear directly.
  function clearAll() {
    if (window.history.state?.campusDest) window.history.back();
    else clearSelection();
  }

  function clearSelection() {
    setQuery('');
    setTarget(null);
    setRoute(null);
    setRouteM(null);
    setPin(null);
    pathRef.current = null;
    setStatus(null);
  }

  return (
    <div id="app">
      <div className="topbar">
        <input
          value={query}
          placeholder={t.searchPlaceholder}
          onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)}
          aria-label={t.searchAria}
        />
        <div className="lang-switch" role="group" aria-label={t.langGroupAria}>
          <button type="button" className={locale === 'he' ? 'on' : ''} onClick={() => setLang('he')} aria-pressed={locale === 'he'}>
            עב
          </button>
          <button type="button" className={locale === 'en' ? 'on' : ''} onClick={() => setLang('en')} aria-pressed={locale === 'en'}>
            EN
          </button>
        </div>
        {target && <button className="icon-btn" onClick={clearAll} aria-label={t.clearAria}>✕</button>}
      </div>

      {open && results.length > 0 && (
        <div className="results" role="listbox">
          {results.map((d) => (
            <div key={d.id} onClick={() => pick(d)} role="option">
              <span>
                {dname(d)}
                {d.kind === 'building' && d.rooms?.length ? ` · ${d.rooms.join(', ')}` : ''}
                {d.confidence === 'low' && <div className="conf-low">{t.unverified}</div>}
              </span>
              <small>
                {d.kind === 'room' ? `${bname(d)} (${t.routesToBuilding})` : locale === 'he' ? d.name_en : d.name_he || ''}
              </small>
            </div>
          ))}
        </div>
      )}

      <CampusMap
        overlayBounds={overlay}
        locale={locale}
        userPos={userPos}
        route={route}
        target={target ? pin ?? [target.lat, target.lng] : null}
        locateSignal={locateSignal}
        // Tapping the map sets a manual position ONLY on /click. Everywhere else the
        // position comes from the GPS only, and a tap is ignored.
        onMapTap={tapToSet ? (p) => { setUserPos(p); setAcc(null); } : undefined}
      />

      {tapToSet && (
        <div className="mode-note" role="note">{t.clickModeNote}</div>
      )}

      <div className={`locate-wrap${target ? ' with-panel' : ''}`}>
        <button type="button" className={`locate-btn${tracking ? ' active' : ''}`} onClick={locate} aria-label={t.locateAria} aria-pressed={tracking}>
          <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
            <circle cx="12" cy="12" r="6.5" fill="none" stroke="currentColor" strokeWidth="2" />
            <circle cx="12" cy="12" r="2.2" fill="currentColor" />
            <path d="M12 1.5v3.5M12 19v3.5M1.5 12H5M19 12h3.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
        </button>
      </div>

      {target && (
      <div className="panel" ref={panelRef}>
        <button type="button" className="panel-close" onClick={clearAll} aria-label={t.clearAria}>✕</button>
        <div className="row">
          <span>
            {target ? (
              target.kind === 'room'
                ? <><b>{dname(target)}</b><br /><small>{t.buildingLabel}: {bname(target)}</small></>
                : <b>{dname(target)}</b>
            ) : t.pickTarget}
            {routeM != null && t.routeSummary(Math.round(routeM), Math.max(1, Math.round(routeM / 80)))}
          </span>
          <button className="recalc" onClick={() => userPos && target && plan(userPos, target)} disabled={!userPos || !target}>
            {t.recalc}
          </button>
        </div>
        {statusText && <div className="warn">{statusText}</div>}
        {!statusText && userPos && (
          <div className="warn">
            {t.location(userPos[0].toFixed(5), userPos[1].toFixed(5))}{acc != null ? t.accuracy(acc) : t.manualPos}
          </div>
        )}
        {target && (
          <div className="warn">
            <a href={`https://www.google.com/maps/dir/?api=1&destination=${target.lat},${target.lng}&travelmode=walking`} target="_blank" rel="noopener noreferrer">{t.gmapsLink}</a>
          </div>
        )}
        {target?.ambiguous && <div className="warn">{t.ambiguousWarn}</div>}
        {target?.flag && <div className="warn">{t.farWarn(target.flag)}</div>}
      </div>
      )}
      {!target && statusText && <div className="toast">{statusText}</div>}
    </div>
  );
}
