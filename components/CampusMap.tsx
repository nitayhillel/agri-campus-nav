'use client';
import { useEffect, useRef } from 'react';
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
      // CARTO Voyager raster tiles (OSM-based, free, no API key). The OSM volunteer
      // tile servers return 403 to browsers that send no valid Referer/User-Agent,
      // as happens inside the preview iframe, so they are not used for the basemap.
      leaflet.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
        subdomains: 'abcd',
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
        referrerPolicy: 'strict-origin-when-cross-origin',
      }).addTo(map);
      map.on('click', (e: any) => tapRef.current([e.latlng.lat, e.latlng.lng]));
      mapRef.current = map;
    })();
    return () => { cancelled = true; };
  }, []);

  // poster overlay (north-up warp of the 2015 map)
  useEffect(() => {
    const map = mapRef.current, Lf = L.current;
    if (!map || !Lf || !overlayBounds) return;
    if (layers.current.overlay) map.removeLayer(layers.current.overlay);
    layers.current.overlay = Lf.imageOverlay('/poster-northup.png', overlayBounds, { opacity: 0.85 }).addTo(map);
    map.fitBounds(overlayBounds, { padding: [10, 10] });
  }, [overlayBounds]);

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

  // destination marker
  useEffect(() => {
    const map = mapRef.current, Lf = L.current;
    if (!map || !Lf) return;
    if (layers.current.target) map.removeLayer(layers.current.target);
    if (target) layers.current.target = Lf.marker(target).addTo(map);
  }, [target]);

  return <div ref={div} className="map" />;
}
