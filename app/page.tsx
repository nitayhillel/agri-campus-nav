'use client';
import Navigator from '../components/Navigator';

// Main app: the position comes from the GPS only. Tapping the map does nothing.
// The tap-to-set-location mode lives on /click (see app/click/page.tsx).
export default function Page() {
  return <Navigator tapToSet={false} />;
}
