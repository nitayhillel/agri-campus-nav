'use client';
import { useEffect, useRef, useState } from 'react';
import 'leaflet/dist/leaflet.css';

export type LatLng = [number, number];

export type LocateSignal = { center: LatLng; minZoom: number; tick: number } | null;

type Props = {
  overlayBounds: [LatLng, LatLng] | null;
  locale: 'he' | 'en';
  userPos: LatLng | null;
  route: LatLng[] | null;
  target: LatLng | null;
  locateSignal: LocateSignal;
  // Optional: when absent (the main app) tapping the map does nothing, so the user's
  // position can only come from the GPS. /click passes a handler to set it by tap.
  onMapTap?: (p: LatLng) => void;
};

// Leaflet is loaded only in the browser (it touches `window`).
export default function CampusMap({ overlayBounds, locale, userPos, route, target, locateSignal, onMapTap }: Props) {
  const div = useRef<HTMLDivElement>(null);
  const L = useRef<any>(null);
  const layers = useRef<{ mask?: any; overlay?: any; user?: any; route?: any; target?: any; accuracy?: any }>({});
  const tilesRef = useRef<any>(null);
  const mapRef = useRef<any>(null);
  // Set once the Leaflet map exists. Refs don't trigger re-renders, so without
  // this the layer effects below can run (and bail out) before the map is ready
  // and then never run again.
  const [mapReady, setMapReady] = useState(false);
  const tapRef = useRef(onMapTap);
  tapRef.current = onMapTap;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const leaflet = (await import('leaflet')).default;
      if (cancelled || !div.current || mapRef.current) return;
      L.current = leaflet;
      const map = leaflet.map(div.current, {
        zoomControl: true,
        attributionControl: true,
        zoomSnap: 0.25,          // smooth fractional zoom (needed for an exact min-zoom fit)
        zoomDelta: 0.5,
        bounceAtZoomLimits: false, // zoom limits are hard stops, no rubber-band past them
      }).setView([31.9055, 34.8055], 17);
      // Basemap: Esri WorldStreetMap (free, no API key). CARTO's raster tiles
      // started requiring an API key (tiles render "API KEY REQUIRED"), so they
      // are no longer used. If Esri tiles fail, fall back to the official OSM
      // tile server (works in real browsers that send a valid Referer).
      const primaryUrl = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';
      const primaryAttr = 'Tiles &copy; Esri &mdash; Source: Esri, DeLorme, NAVTEQ, USGS, Intermap, iPC, NRCAN, Esri Japan, METI, Esri China (Hong Kong), Esri (Thailand), TomTom, 2012';
      const fallbackUrl = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
      const fallbackAttr = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
      const tiles = leaflet.tileLayer(primaryUrl, { maxZoom: 19, attribution: primaryAttr }).addTo(map);
      tilesRef.current = tiles;
      let fellBack = false;
      let tileErrors = 0;
      tiles.on('tileerror', () => {
        tileErrors += 1;
        if (!fellBack && tileErrors >= 4) {
          fellBack = true;
          tiles.setUrl(fallbackUrl);
          tiles.options.attribution = fallbackAttr;
          const ctrl = (map as any).attributionControl;
          if (ctrl) {
            ctrl.removeAttribution(primaryAttr);
            ctrl.addAttribution(fallbackAttr);
          }
        }
      });
      if (tapRef.current) {
        map.on('click', (e: any) => tapRef.current?.([e.latlng.lat, e.latlng.lng]));
      }
      mapRef.current = map;
      setMapReady(true);
    })();
    return () => { cancelled = true; };
  }, []);

  // poster overlay (north-up warp of the 2015 map, Hebrew or English to match
  // the UI language).
  // the screen and the user can't pan or zoom out past it.
  useEffect(() => {
    const map = mapRef.current, Lf = L.current;
    if (!map || !Lf || !overlayBounds) return;
    if (layers.current.overlay) map.removeLayer(layers.current.overlay);
    const url = locale === 'he' ? '/poster-northup-he.png' : '/poster-northup.png';
    layers.current.overlay = Lf.imageOverlay(url, overlayBounds, { opacity: 0.85 }).addTo(map);
    const bounds = Lf.latLngBounds(overlayBounds);
    // Letterbox mask: an opaque world-sized polygon with a hole exactly over
    // the poster, in a pane above the tiles but below the poster. When the user
    // zooms out far enough to see the whole poster, the area around it shows as
    // solid dark bars instead of surrounding streets.
    if (!map.getPane('mask')) {
      const pane = map.createPane('mask');
      pane.style.zIndex = '350';
      pane.style.pointerEvents = 'none';
    }
    if (!layers.current.mask) {
      const sw = bounds.getSouthWest(), ne = bounds.getNorthEast();
      layers.current.mask = Lf.polygon(
        [
          [[-89, -720], [89, -720], [89, 720], [-89, 720]],
          [[sw.lat, sw.lng], [ne.lat, sw.lng], [ne.lat, ne.lng], [sw.lat, ne.lng]],
        ],
        { pane: 'mask', stroke: false, fillColor: '#101f16', fillOpacity: 1, interactive: false, renderer: Lf.svg({ pane: 'mask', padding: 3 }) }
      ).addTo(map);
    }
    // Keep the basemap itself campus-only too: tiles outside the bounds are
    // never loaded, so even a transient gap (resize, bounce) shows the map
    // backdrop instead of surrounding streets. Set before fitBounds so the
    // first tiles already respect it.
    if (tilesRef.current) tilesRef.current.options.bounds = bounds;
    // Start filled (campus covers the screen), but allow zooming out until
    // the whole poster is visible; maxBounds keeps it centred, the mask hides
    // everything around it. Recomputed on resize/rotation.
    map.setMaxBounds(bounds);
    const clampZoom = () => map.setMinZoom(map.getBoundsZoom(bounds, false));
    clampZoom();
    map.setView(bounds.getCenter(), map.getBoundsZoom(bounds, true), { animate: false });
    map.on('resize', clampZoom);
    return () => { map.off('resize', clampZoom); };
  }, [overlayBounds, locale, mapReady]);

  // user position
  useEffect(() => {
    const map = mapRef.current, Lf = L.current;
    if (!map || !Lf) return;
    if (layers.current.user) map.removeLayer(layers.current.user);
    if (userPos) {
      layers.current.user = Lf.marker(userPos, {
        icon: Lf.divIcon({ className: '', html: '<div class="pulse"></div>', iconSize: [16, 16] }),
      }).addTo(map);
    }
  }, [userPos, mapReady]);

  // route polyline
  useEffect(() => {
    const map = mapRef.current, Lf = L.current;
    if (!map || !Lf) return;
    if (layers.current.route) map.removeLayer(layers.current.route);
    if (route && route.length > 1) {
      layers.current.route = Lf.polyline(route, { color: '#1a73e8', weight: 6, opacity: 0.85 }).addTo(map);
    }
  }, [route, mapReady]);

  // destination marker: an inline-SVG pin via divIcon, so it needs no image
  // assets (Leaflet's default PNG marker 404s under bundlers and renders as a
  // broken-image placeholder).
  useEffect(() => {
    const map = mapRef.current, Lf = L.current;
    if (!map || !Lf) return;
    if (layers.current.target) map.removeLayer(layers.current.target);
    if (target) {
      layers.current.target = Lf.marker(target, {
        icon: Lf.divIcon({
          className: 'dest-pin',
          html: '<svg width="30" height="42" viewBox="0 0 30 42" aria-hidden="true"><path d="M15 1.5C7.6 1.5 1.5 7.6 1.5 15c0 10.2 13.5 25.5 13.5 25.5S28.5 25.2 28.5 15C28.5 7.6 22.4 1.5 15 1.5z" fill="#d93025" stroke="#ffffff" stroke-width="2"/><circle cx="15" cy="15" r="5.5" fill="#ffffff"/></svg>',
          iconSize: [30, 42],
          iconAnchor: [15, 41],
        }),
      }).addTo(map);
    }
  }, [target, mapReady]);

  // "locate me": smooth-fly to the user's position (never zooming out).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !locateSignal) return;
    map.flyTo(locateSignal.center, Math.max(map.getZoom(), locateSignal.minZoom), { duration: 0.8 });
  }, [locateSignal, mapReady]);

  return <div ref={div} className="map" />;
}
