import { NoData } from './components/worldmap/NoData';
import { WorldMapPage } from './components/worldmap/WorldMapPage';
import { getWorldSnapshot } from './lib/worldmap/data';

/** Rendered per request, so `next build` never queries the database. */
export const dynamic = 'force-dynamic';

/** The landing page: the World Map, opened on the week in `?week=YYYY-MM-DD` or the newest. */
export default async function Home({ searchParams }: { searchParams: Promise<{ week?: string | string[] }> }) {
  const { week } = await searchParams;
  const snapshot = await getWorldSnapshot(typeof week === 'string' ? week : undefined);
  if (snapshot === null) return <NoData />;
  return <WorldMapPage initial={snapshot} />;
}
