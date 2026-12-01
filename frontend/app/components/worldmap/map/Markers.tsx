'use client';

import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import maplibregl, { type Map as MapLibreMap } from 'maplibre-gl';
import { STAGGER, T } from '@/app/lib/worldmap/animation';
import { COUNTRY_COORDS } from '@/app/lib/country-coords';
import type { CountrySummary } from '@/app/lib/worldmap/types';
import { Marker } from './Marker';

/** Marker order: the order of `COUNTRY_COORDS`, so later countries draw over earlier ones. */
const ISO_CODES = Object.keys(COUNTRY_COORDS);

/** Each country's place in the west to east order, which staggers the load pop. */
const WEST_TO_EAST: Record<string, number> = Object.fromEntries(
  [...ISO_CODES].sort((a, b) => COUNTRY_COORDS[a][0] - COUNTRY_COORDS[b][0]).map((iso2, index) => [iso2, index]),
);

/** How long after the live map has drawn the first marker pops. */
const FIRST_POP = T.markers;

type MarkersProps = {
  map: MapLibreMap;
  countries: Record<string, CountrySummary>;
  /** ISO2 of the selected country; null when none. */
  selected: string | null;
  /** The map has been revealed; markers may pop in. */
  revealed: boolean;
  onSelect: (iso2: string) => void;
};

/**
 * The risk markers. MapLibre owns one positioned element per country (so markers follow the
 * camera and keep their screen size under zoom); React renders each `Marker` into its element.
 */
export function Markers({ map, countries, selected, revealed, onSelect }: MarkersProps) {
  const [elements, setElements] = useState<Record<string, HTMLDivElement>>({});

  useEffect(() => {
    const created: Record<string, HTMLDivElement> = {};
    const markers = ISO_CODES.map((iso2) => {
      const element = document.createElement('div');
      created[iso2] = element;
      return new maplibregl.Marker({ element, anchor: 'center' }).setLngLat(COUNTRY_COORDS[iso2]).addTo(map);
    });
    setElements(created);
    return () => markers.forEach((marker) => marker.remove());
  }, [map]);

  const rated = useMemo(() => ISO_CODES.filter((iso2) => countries[iso2]), [countries]);

  return (
    <>
      {rated.map((iso2) =>
        elements[iso2]
          ? createPortal(
              <Marker
                iso2={iso2}
                country={countries[iso2]}
                selected={iso2 === selected}
                revealed={revealed}
                delay={FIRST_POP + WEST_TO_EAST[iso2] * STAGGER.marker}
                index={WEST_TO_EAST[iso2]}
                onSelect={onSelect}
              />,
              elements[iso2],
              iso2,
            )
          : null,
      )}
    </>
  );
}
