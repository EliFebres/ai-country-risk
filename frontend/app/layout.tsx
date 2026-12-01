import type { Metadata } from 'next';
import { Rajdhani, Share_Tech_Mono } from 'next/font/google';
import { UI_SCALE_SCRIPT } from './lib/worldmap/scale';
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

/** The page title and description of both pages. */
export const metadata: Metadata = {
  title: 'AI Country Risk',
  description: 'Weekly geopolitical investment risk scores by country.',
};

/** Root layout: loads the two fonts as CSS variables and sets the UI scale `--s` before the first paint. */
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${fontUi.variable} ${fontMono.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: UI_SCALE_SCRIPT }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
