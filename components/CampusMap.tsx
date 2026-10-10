'use client';
import { useEffect, useRef, useState } from 'react';
import 'leaflet/dist/leaflet.css';

export type LatLng = [number, number];

type Props = {
  overlayBounds: [LatLng, LatLng] | null;
  userPos: LatLng | null;
  route: LatLng[] | null;
  target: LatLng | null;
  onMapTap: (p: LatLng) => void;
};

// Leaflet is loaded only in the browser (it touches `window`).
export default function CampusMap({ overlayBounds, userPos, route, target, onMapTap }: Props) {
  const div = useRef<HTMLDivElement>(null);
  const L = useRef<any>(null);
  const layers = useRef<{ overlay?: any; user?: any; route?: any; target?: any; accuracy?: any }>({});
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
      const map = leaflet.map(div.current, { zoomControl: true, attributionControl: true })
        .setView([31.9055, 34.8055], 17);
      // Basemap: Esri WorldStreetMap (free, no API key). CARTO's raster tiles
      // started requiring an API key (tiles render "API KEY REQUIRED"), so they
      // are no longer used. If Esri tiles fail, fall back to the official OSM
      // tile server (works in real browsers that send a valid Referer).
      const primaryUrl = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';
      const primaryAttr = 'Tiles &copy; Esri &mdash; Source: Esri, DeLorme, NAVTEQ, USGS, Intermap, iPC, NRCAN, Esri Japan, METI, Esri China (Hong Kong), Esri (Thailand), TomTom, 2012';
      const fallbackUrl = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
      const fallbackAttr = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
      const tiles = leaflet.tileLayer(primaryUrl, { maxZoom: 19, attribution: primaryAttr }).addTo(map);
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
      map.on('click', (e: any) => tapRef.current([e.latlng.lat, e.latlng.lng]));
      mapRef.current = map;
      setMapReady(true);
    })();
    return () => { cancelled = true; };
  }, []);

  // poster overlay (north-up warp of the 2015 map). The map is locked to the
  // overlay: the campus always fills the screen and the user can't pan or
  // zoom out past it.
  useEffect(() => {
    const map = mapRef.current, Lf = L.current;
    if (!map || !Lf || !overlayBounds) return;
    if (layers.current.overlay) map.removeLayer(layers.current.overlay);
    layers.current.overlay = Lf.imageOverlay('/poster-northup.png', overlayBounds, { opacity: 0.85 }).addTo(map);
    const bounds = Lf.latLngBounds(overlayBounds);
    map.fitBounds(bounds, { padding: [10, 10] });
    map.setMaxBounds(bounds);
    // Don't allow zooming out past the point where the campus fills the screen
    // (recomputed on resize so rotation/resize can't open a gap at the edges).
    const clampZoom = () => map.setMinZoom(map.getBoundsZoom(bounds));
    clampZoom();
    map.on('resize', clampZoom);
    return () => { map.off('resize', clampZoom); };
  }, [overlayBounds, mapReady]);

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
  }, [userPos]);

  // route polyline
  useEffect(() => {
    const map = mapRef.current, Lf = L.current;
    if (!map || !Lf) return;
    if (layers.current.route) map.removeLayer(layers.current.route);
    if (route && route.length > 1) {
      layers.current.route = Lf.polyline(route, { color: '#1a73e8', weight: 6, opacity: 0.85 }).addTo(map);
    }
  }, [route]);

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

  return <div ref={div} className="map" />;
}
