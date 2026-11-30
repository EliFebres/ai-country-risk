'use client';

import type { CSSProperties } from 'react';
import Link from 'next/link';
import { MotionConfig } from 'motion/react';
import { T, timelineVars } from '@/app/lib/worldmap/animation';
import type { WorldSnapshot } from '@/app/lib/worldmap/types';
import { Atmosphere, Background } from '../worldmap/Background';
import { Header } from '../worldmap/header/Header';
import { LoadProvider } from '../worldmap/LoadContext';
import { Stage, useStageScale } from '../worldmap/Stage';
import { GlassPanel } from '../worldmap/ui/GlassPanel';
import { Code } from '../worldmap/ui/Code';
import { Label } from '../worldmap/ui/Label';
import { UiLayer } from '../worldmap/UiLayer';
import { useLoadSequence } from '../worldmap/useLoadSequence';
import pageStyles from '../worldmap/WorldMapPage.module.css';
import styles from './CountryDetailStub.module.css';

const TIMELINE_STYLE = timelineVars() as CSSProperties;

type CountryDetailStubProps = {
  /** ISO2 from the route. */
  iso2: string;
  /** The country's name, when the code is a rated country. */
  name: string | null;
  /** Title, coverage, model and repository link for the shared header. */
  info: WorldSnapshot['header'];
};

/**
 * Placeholder for the Country Detail page, so the tab, the Detail button and the markers have
 * somewhere to go: the shared header with the Country Detail tab active, and one glass panel.
 * The real page is designed in a later session.
 */
export function CountryDetailStub({ iso2, name, info }: CountryDetailStubProps) {
  const { load } = useLoadSequence();
  useStageScale();
  return (
    <MotionConfig reducedMotion={load.reduced ? 'always' : 'never'}>
      <LoadProvider value={load}>
        <div className={pageStyles.page} style={TIMELINE_STYLE} data-idle={load.idle ? 'run' : 'off'} data-reduced={load.reduced}>
          <Stage>
            <Background />
            <Atmosphere />
            <UiLayer header={<Header info={info} active="detail" detailIso2={iso2} />}>
              <div className={styles.center}>
                <GlassPanel className={styles.panel} at={T.left} from={{ y: 12 }} scanSeconds={9}>
                  <Label size={11} tone="bright">
                    Country detail // next
                  </Label>
                  <Code size={10} tone="mid">
                    {name ? `${name} // ${iso2}` : iso2}
                  </Code>
                  <Link className={styles.back} href="/">
                    <span className={styles.arrow}>&larr;</span>
                    Back to the world map
                  </Link>
                </GlassPanel>
              </div>
            </UiLayer>
          </Stage>
        </div>
      </LoadProvider>
    </MotionConfig>
  );
}
