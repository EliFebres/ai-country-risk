'use client';

import { memo, useEffect, useId, useMemo, useRef, type CSSProperties } from 'react';
import { buildMembrane, MEMBRANE_SIZE, type Loop, type Track } from '@/app/lib/country/membrane';
import type { PulseState } from '@/app/lib/country/types';
import { useLoad } from '../../worldmap/LoadContext';
import styles from './Membrane.module.css';

/** With `?still=1` the sphere is frozen at this moment of its loops, in seconds, so screenshots repeat. */
const FROZEN_AT = 4;

const f1 = (v: number): string => v.toFixed(1);

/** A SMIL loop on one attribute. */
function Animate({ attribute, loop }: { attribute: string; loop: Loop }) {
  return <animate attributeName={attribute} values={loop.values} dur={loop.dur} begin={loop.begin} repeatCount="indefinite" />;
}

/** The two loops that move a point along a node's track. */
function Follow({ x, y, track }: { x: string; y: string; track: Track }) {
  return (
    <>
      <Animate attribute={x} loop={{ values: track.xs, dur: track.dur, begin: track.begin }} />
      <Animate attribute={y} loop={{ values: track.ys, dur: track.dur, begin: track.begin }} />
    </>
  );
}

type MembraneProps = {
  state: PulseState;
  /** Freeze the loops once the load sequence has landed (`?still=1`). */
  frozen: boolean;
};

/**
 * The Risk Pulse sphere of one state: halo, edges, flashing edges, nodes, hubs, surface
 * particles and debris, moving on SMIL loops (no JavaScript per frame). It assembles on load:
 * halo, nodes back to front, edges, hubs, particles.
 */
export const Membrane = memo(function Membrane({ state, frozen }: MembraneProps) {
  const id = useId().replace(/:/g, '');
  const { landed, idle, reduced } = useLoad();
  const svg = useRef<SVGSVGElement>(null);
  const membrane = useMemo(() => buildMembrane(state), [state]);
  const { nodes, center } = membrane;

  // The loops run from the first paint, so the sphere is already breathing as it assembles. They
  // stop under reduced motion, with ?still=1, and while the tab is hidden.
  useEffect(() => {
    const node = svg.current;
    if (!node) return;
    if (reduced || (landed && !idle)) {
      if (frozen || reduced) node.setCurrentTime(FROZEN_AT);
      node.pauseAnimations();
    } else {
      node.unpauseAnimations();
    }
  }, [landed, idle, reduced, frozen]);

  const edge = (a: number, b: number) => ({ x1: f1(nodes[a].x), y1: f1(nodes[a].y), x2: f1(nodes[b].x), y2: f1(nodes[b].y) });
  const order = (index: number): CSSProperties => ({ '--i': index }) as CSSProperties;

  return (
    <svg
      ref={svg}
      className={styles.membrane}
      role="img"
      aria-label={`Risk Pulse, ${state} state`}
      viewBox={`0 0 ${MEMBRANE_SIZE} ${MEMBRANE_SIZE}`}
      preserveAspectRatio="xMidYMid meet"
    >
      <defs>
        <radialGradient id={`${id}-halo`} cx="50%" cy="50%" r="50%">
          <stop offset="0" stopColor={membrane.glow} stopOpacity=".34" />
          <stop offset=".7" stopColor={membrane.glow} stopOpacity=".08" />
          <stop offset="1" stopColor={membrane.glow} stopOpacity="0" />
        </radialGradient>
        <filter id={`${id}-blur`} x="-30%" y="-30%" width="160%" height="160%">
          <feGaussianBlur stdDeviation="2.4" />
        </filter>
      </defs>

      <circle className={styles.halo} cx={center} cy={center} r={f1(membrane.haloRadius)} fill={`url(#${id}-halo)`} />

      <g fill="none" stroke={membrane.color} strokeWidth=".7" strokeLinecap="round">
        {membrane.edges.map(({ a, b, opacity }, index) => (
          <line key={index} className={styles.edge} style={order(index / membrane.edges.length)} {...edge(a, b)} strokeOpacity={opacity.toFixed(2)}>
            <Follow x="x1" y="y1" track={nodes[a].track} />
            <Follow x="x2" y="y2" track={nodes[b].track} />
          </line>
        ))}
      </g>

      <g className={styles.hot} fill="none" stroke={membrane.bright} strokeWidth="1.1" strokeLinecap="round">
        {membrane.hotEdges.map(({ a, b, flash }, index) => (
          <line key={index} {...edge(a, b)} strokeOpacity=".9">
            <Follow x="x1" y="y1" track={nodes[a].track} />
            <Follow x="x2" y="y2" track={nodes[b].track} />
            <Animate attribute="stroke-opacity" loop={flash} />
          </line>
        ))}
      </g>

      <g fill={membrane.color}>
        {nodes.map((node, index) => (
          <circle
            key={index}
            className={styles.node}
            style={order(node.depth)}
            cx={f1(node.x)}
            cy={f1(node.y)}
            r={node.front ? 2.4 : 1.6}
            fillOpacity={node.front ? 0.95 : 0.4}
          >
            <Follow x="cx" y="cy" track={node.track} />
          </circle>
        ))}
      </g>

      <g fill={membrane.bright} filter={`url(#${id}-blur)`}>
        {membrane.hubs.map(({ node, pulse }, index) => (
          <circle key={index} className={styles.hub} style={order(index)} cx={f1(nodes[node].x)} cy={f1(nodes[node].y)} r="4.2" fillOpacity=".9">
            <Follow x="cx" y="cy" track={nodes[node].track} />
            <Animate attribute="fill-opacity" loop={pulse} />
          </circle>
        ))}
      </g>

      <g className={styles.particles} fill={membrane.color}>
        {membrane.particles.map((particle, index) => (
          <circle key={index} cx={f1(particle.x)} cy={f1(particle.y)} r={f1(particle.r)} fillOpacity={particle.opacity.toFixed(2)}>
            <Animate attribute="cx" loop={particle.cx} />
            <Animate attribute="cy" loop={particle.cy} />
          </circle>
        ))}
      </g>

      {membrane.debris.length > 0 && (
        <g className={styles.particles} fill={membrane.bright}>
          {membrane.debris.map((piece, index) => {
            const flight = { dur: piece.dur, begin: piece.begin };
            return (
              <circle key={index} cx={f1(piece.x0)} cy={f1(piece.y0)} r="1.4" fillOpacity=".9">
                <Animate attribute="cx" loop={{ values: `${f1(piece.x0)};${f1(piece.x1)}`, ...flight }} />
                <Animate attribute="cy" loop={{ values: `${f1(piece.y0)};${f1(piece.y1)}`, ...flight }} />
                <Animate attribute="fill-opacity" loop={{ values: '.9;0', ...flight }} />
              </circle>
            );
          })}
        </g>
      )}
    </svg>
  );
});
