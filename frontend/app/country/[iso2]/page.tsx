import { CountryDetailPage } from '@/app/components/country/CountryDetailPage';
import { getCountrySnapshot } from '@/app/lib/country/data';
import { getWorldSnapshot } from '@/app/lib/worldmap/data';

/** The Country Detail route: one country's deep view, on the static sample until wire-up. */
export default async function CountryDetailRoute({ params }: { params: Promise<{ iso2: string }> }) {
  const iso2 = (await params).iso2.toUpperCase();
  return <CountryDetailPage iso2={iso2} initial={getCountrySnapshot(iso2)} info={getWorldSnapshot().header} />;
}
