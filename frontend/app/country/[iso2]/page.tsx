import { CountryDetailPage } from '@/app/components/country/CountryDetailPage';
import { getCountryNeighbours, getCountrySnapshot } from '@/app/lib/country/data';
import { getWorldSnapshot } from '@/app/lib/worldmap/data';
import { REPO_URL, TITLE } from '@/app/lib/worldmap/shape';

/** Every request reads the database, so `next build` never does. */
export const dynamic = 'force-dynamic';

/** The header when the database holds no week at all: nothing is rated. */
const EMPTY_HEADER = { title: TITLE, coverage: { rated: 0, total: 0 }, model: null, repo_url: REPO_URL };

type RouteProps = {
  params: Promise<{ iso2: string }>;
  searchParams: Promise<{ week?: string | string[] }>;
};

/** The Country Detail route: one country in the week of `?week=`, or the latest. */
export default async function CountryDetailRoute({ params, searchParams }: RouteProps) {
  const iso2 = (await params).iso2.toUpperCase();
  const requested = (await searchParams).week;
  const week = typeof requested === 'string' ? requested : undefined;
  const [snapshot, neighbours, latest] = await Promise.all([
    getCountrySnapshot(iso2, week),
    getCountryNeighbours(iso2, week),
    // The picker lists the country's weeks up to the latest, whichever week the URL opens on.
    week ? getCountrySnapshot(iso2) : null,
  ]);
  const weeks = (latest ?? snapshot)?.weeks ?? [];
  const info = snapshot ? snapshot.header : ((await getWorldSnapshot())?.header ?? EMPTY_HEADER);
  // The page holds the week it shows in state, so another country or week starts it afresh.
  return <CountryDetailPage key={`${iso2}:${snapshot?.run_date ?? 'none'}`} iso2={iso2} initial={snapshot} weeks={weeks} info={info} neighbours={neighbours} />;
}
