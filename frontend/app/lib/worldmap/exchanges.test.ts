// Tests of the exchange hours: open and closed across time zones, daylight saving and weekends, and the session in the viewer's zone.

import { describe, expect, it } from 'vitest';
import { EXCHANGES, exchangeStatus, exchangeStatuses } from './exchanges';

const exchange = (code: string) => {
  const found = EXCHANGES.find((e) => e.code === code);
  if (!found) throw new Error(`no exchange ${code}`);
  return found;
};
/** A status as a viewer in UTC sees it, unless another offset (minutes east of UTC) is given. */
const status = (code: string, iso: string, viewerOffset = 0) => exchangeStatus(exchange(code), new Date(iso), viewerOffset);

describe('exchangeStatus', () => {
  it('opens and closes New York on the minute, in winter time', () => {
    // 2026-12-02 is a Wednesday; New York is UTC-5.
    expect(status('NYSE', '2026-12-02T14:29:00Z').open).toBe(false);
    expect(status('NYSE', '2026-12-02T14:30:00Z').open).toBe(true);
    expect(status('NYSE', '2026-12-02T20:59:59Z').open).toBe(true);
    expect(status('NYSE', '2026-12-02T21:00:00Z').open).toBe(false);
    expect(status('NYSE', '2026-12-02T15:00:00Z').session).toBe('14:30–21:00');
  });

  it('follows daylight saving', () => {
    expect(status('NYSE', '2026-07-01T13:45:00Z')).toMatchObject({ open: true, session: '13:30–20:00' });
    expect(status('LSE', '2026-07-01T07:30:00Z')).toMatchObject({ open: true, session: '07:00–15:30' });
    expect(status('LSE', '2026-12-02T07:30:00Z')).toMatchObject({ open: false, session: '08:00–16:30' });
  });

  it('uses the local weekday, not the UTC one', () => {
    // Sunday 23:30 UTC is Monday 10:30 in Sydney (UTC+11 in December).
    expect(status('ASX', '2026-12-06T23:30:00Z')).toMatchObject({ open: true, session: '23:00–05:00' });
    // Friday 23:30 UTC is Saturday there.
    expect(status('ASX', '2026-12-04T23:30:00Z').open).toBe(false);
  });

  it('trades Riyadh Sunday to Thursday', () => {
    expect(status('TASI', '2026-12-06T08:00:00Z').open).toBe(true);
    expect(status('TASI', '2026-12-04T08:00:00Z').open).toBe(false);
  });

  it("gives the session in the viewer's time zone", () => {
    // New York's 09:30 to 16:00, seen from New York (UTC-5 in December) and from Tokyo (UTC+9).
    expect(status('NYSE', '2026-12-02T15:00:00Z', -300).session).toBe('09:30–16:00');
    expect(status('NYSE', '2026-12-02T15:00:00Z', 540).session).toBe('23:30–06:00');
  });

  it('closes everything on a Saturday', () => {
    expect(exchangeStatuses(new Date('2026-12-05T12:00:00Z')).filter((s) => s.open)).toEqual([]);
  });
});
