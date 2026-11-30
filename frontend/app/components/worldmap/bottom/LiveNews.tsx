'use client';

import { useState } from 'react';
import { motion } from 'motion/react';
import { D, EASE, STAGGER, sec } from '@/app/lib/worldmap/animation';
import type { LiveChannel } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { Label } from '../ui/Label';
import styles from './LiveNews.module.css';

/**
 * A YouTube channel's current live stream, muted so it may autoplay. The same embed the
 * original dashboard's Live TV pane used.
 */
const streamUrl = (channelId: string): string =>
  `https://www.youtube.com/embed/live_stream?channel=${channelId}&autoplay=1&mute=1`;

/** The LIVE badge in the column's head row: a pulsing accent dot, its label and the channel. */
export function LiveBadge({ live, channel }: { live: boolean; channel?: LiveChannel }) {
  if (!live) return null;
  return (
    <div className={styles.badge}>
      <div className={styles.dot} />
      <Label tone="warm">Live</Label>
      {channel && <Code>{`// ${channel.label}`}</Code>}
    </div>
  );
}

type LiveNewsProps = {
  /** The channels the player can show, in order; it plays the first. */
  channels: LiveChannel[];
  /** When the player appears during the load sequence, in ms. */
  at: number;
};

/**
 * The live news player: the first channel's YouTube live stream, muted, in the 16:9 box. Until
 * the stream has loaded (or when there is no channel), the box shows a play triangle.
 */
export function LiveNews({ channels, at }: LiveNewsProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  const channel = channels[0];
  const [loaded, setLoaded] = useState(false);

  return (
    <div className={styles.box} data-loaded={loaded}>
      <motion.div
        className={styles.play}
        initial={{ scale: 0, opacity: 0 }}
        animate={started ? { scale: 1, opacity: 1 } : undefined}
        transition={{ duration: sec(D.block), delay: sec(delay + STAGGER.playButton), ease: EASE.enter }}
      >
        <div className={styles.playGlow} />
        <div className={styles.triangle} />
      </motion.div>
      {channel ? (
        <iframe
          key={channel.key}
          className={styles.stream}
          src={streamUrl(channel.id)}
          title={`${channel.label} live stream`}
          allow="autoplay; encrypted-media; picture-in-picture"
          allowFullScreen
          // YouTube refuses embeds that arrive without the page's origin (error 153).
          referrerPolicy="strict-origin-when-cross-origin"
          onLoad={() => setLoaded(true)}
        />
      ) : (
        <Code className={styles.caption}>No stream</Code>
      )}
    </div>
  );
}
