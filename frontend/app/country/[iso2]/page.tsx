import { CountryDetailStub } from '@/app/components/country/CountryDetailStub';
import { getWorldSnapshot } from '@/app/lib/worldmap/data';

/** The Country Detail route. A stub in this session: the real page is designed later. */
export default async function CountryDetailPage({ params }: { params: Promise<{ iso2: string }> }) {
  const iso2 = (await params).iso2.toUpperCase();
  const snapshot = getWorldSnapshot();
  return <CountryDetailStub iso2={iso2} name={snapshot.countries[iso2]?.name ?? null} info={snapshot.header} />;
}
