// app/lib/worldmap/channels.ts
// The live news channels the World Map's stream player offers.

import type { LiveChannel } from './types';

/** The stream player's channels, in the order the picker shows them. */
export const LIVE_CHANNELS: LiveChannel[] = [
  { key: 'bloomberg', label: 'Bloomberg', id: 'UCUMZ7gohGI9HcU9VNsr2FJQ' },
  { key: 'euronews', label: 'Euronews', id: 'UCSrZ3UV4jOidv8ppoVuvW9Q' },
  { key: 'dw', label: 'DW News', id: 'UCknLrEdhRCp1aegoMqRaCZg' },
  { key: 'aljazeera', label: 'Al Jazeera', id: 'UCNye-wNBqNL5ZzHSJj3l8Bg' },
  { key: 'cna', label: 'CNA', id: 'UC83jt4dlz1Gjl58fzQrrKZg' },
];
