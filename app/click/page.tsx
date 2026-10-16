'use client';
import Navigator from '../../components/Navigator';

// Same navigator, plus tap-to-set-location: tapping the map puts "my location" there
// (no GPS needed). Meant for testing and for desktop use — the app itself is GPS-only,
// so this mode is kept off the main page and reachable only at /click.
export default function Page() {
  return <Navigator tapToSet />;
}
