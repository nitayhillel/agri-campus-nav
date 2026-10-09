import type { Metadata, Viewport } from 'next';
import './globals.css';
import RegisterSW from '../components/RegisterSW';

export const metadata: Metadata = {
  title: 'Campus Navigator | Faculty of Agriculture, Rehovot',
  description: 'Offline-capable campus navigation for the Robert H. Smith Faculty of Agriculture, Food and Environment.',
  manifest: '/manifest.webmanifest',
  icons: { icon: '/icons/icon-192.png', apple: '/icons/icon-192.png' },
};

export const viewport: Viewport = {
  themeColor: '#2f6b3a',
  width: 'device-width',
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="he" dir="rtl">
      <body>
        {children}
        <RegisterSW />
      </body>
    </html>
  );
}
