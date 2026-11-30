import { WorldMapPage } from './components/worldmap/WorldMapPage';
import { getWorldSnapshot } from './lib/worldmap/data';

/** The landing page: the World Map, opened on the newest week. */
export default function Home() {
  return <WorldMapPage initial={getWorldSnapshot()} />;
}
