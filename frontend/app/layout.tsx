import type { Metadata } from 'next';
import { Rajdhani, Share_Tech_Mono } from 'next/font/google';
import './globals.css';

const fontUi = Rajdhani({
  variable: '--font-ui',
  subsets: ['latin'],
  weight: ['500', '600', '700'],
  display: 'block',
});

const fontMono = Share_Tech_Mono({
  variable: '--font-mono',
  subsets: ['latin'],
  weight: '400',
  display: 'block',
});

export const metadata: Metadata = {
  title: 'AI Country Risk',
  description: 'Weekly geopolitical investment risk scores by country.',
};

/**
 * Sets the stage scale `--s` (viewport width / 1440) before the first paint, so the page never
 * flashes at the wrong size. `Stage.tsx` keeps it current on resize.
 */
const STAGE_SCALE_SCRIPT =
  "document.documentElement.style.setProperty('--s', String(window.innerWidth / 1440));";

/** Root layout: loads the two fonts as CSS variables and sets the stage scale early. */
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${fontUi.variable} ${fontMono.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: STAGE_SCALE_SCRIPT }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
