// The World Markets table: the exchanges and whether each is open. Regular hours only: no holidays, no lunch breaks.

/** One stock exchange and its regular trading hours in its own time zone. */
export type Exchange = {
  code: string;
  name: string;
  country: string;
  /** The country's flag file in /flags. */
  iso2: string;
  /** IANA time zone the hours are kept in, so daylight saving is followed. */
  timeZone: string;
  /** Opening time, in minutes after local midnight. */
  open: number;
  /** Closing time, in minutes after local midnight. */
  close: number;
  /** Local weekdays it trades (0 = Sunday). */
  days: number[];
};

const at = (hour: number, minute = 0): number => hour * 60 + minute;
const WEEKDAYS = [1, 2, 3, 4, 5];

/** The exchanges, largest by traded value first. */
export const EXCHANGES: Exchange[] = [
  { code: 'NYSE', name: 'New York Stock Exchange', country: 'United States', iso2: 'US', timeZone: 'America/New_York', open: at(9, 30), close: at(16), days: WEEKDAYS },
  { code: 'SSE', name: 'Shanghai Stock Exchange', country: 'China', iso2: 'CN', timeZone: 'Asia/Shanghai', open: at(9, 30), close: at(15), days: WEEKDAYS },
  { code: 'TSE', name: 'Tokyo Stock Exchange', country: 'Japan', iso2: 'JP', timeZone: 'Asia/Tokyo', open: at(9), close: at(15, 30), days: WEEKDAYS },
  { code: 'NSE', name: 'National Stock Exchange of India', country: 'India', iso2: 'IN', timeZone: 'Asia/Kolkata', open: at(9, 15), close: at(15, 30), days: WEEKDAYS },
  { code: 'LSE', name: 'London Stock Exchange', country: 'United Kingdom', iso2: 'GB', timeZone: 'Europe/London', open: at(8), close: at(16, 30), days: WEEKDAYS },
  { code: 'PAR', name: 'Euronext Paris', country: 'France', iso2: 'FR', timeZone: 'Europe/Paris', open: at(9), close: at(17, 30), days: WEEKDAYS },
  { code: 'TSX', name: 'Toronto Stock Exchange', country: 'Canada', iso2: 'CA', timeZone: 'America/Toronto', open: at(9, 30), close: at(16), days: WEEKDAYS },
  { code: 'FRA', name: 'Frankfurt Stock Exchange', country: 'Germany', iso2: 'DE', timeZone: 'Europe/Berlin', open: at(9), close: at(17, 30), days: WEEKDAYS },
  { code: 'ASX', name: 'Australian Securities Exchange', country: 'Australia', iso2: 'AU', timeZone: 'Australia/Sydney', open: at(10), close: at(16), days: WEEKDAYS },
  { code: 'B3', name: 'B3 (Brasil Bolsa Balcão)', country: 'Brazil', iso2: 'BR', timeZone: 'America/Sao_Paulo', open: at(10), close: at(17), days: WEEKDAYS },
  { code: 'TASI', name: 'Saudi Exchange (Tadawul)', country: 'Saudi Arabia', iso2: 'SA', timeZone: 'Asia/Riyadh', open: at(10), close: at(15), days: [0, 1, 2, 3, 4] },
  { code: 'JSE', name: 'Johannesburg Stock Exchange', country: 'South Africa', iso2: 'ZA', timeZone: 'Africa/Johannesburg', open: at(9), close: at(17), days: WEEKDAYS },
  { code: 'SGX', name: 'Singapore Exchange', country: 'Singapore', iso2: 'SG', timeZone: 'Asia/Singapore', open: at(9), close: at(17), days: WEEKDAYS },
];

/** An exchange at one moment: open or closed, and today's session in the viewer's time zone (`09:30–16:00`). */
export type ExchangeStatus = { exchange: Exchange; open: boolean; session: string };

const MINUTES_PER_DAY = 1440;
const formatters = new Map<string, Intl.DateTimeFormat>();

/** The wall clock of `timeZone` at `now`: its weekday, minutes after midnight, and offset from UTC in minutes. */
function localClock(timeZone: string, now: Date): { day: number; minutes: number; offset: number } {
  let formatter = formatters.get(timeZone);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat('en-US', {
      timeZone,
      hourCycle: 'h23',
      year: 'numeric',
      month: 'numeric',
      day: 'numeric',
      hour: 'numeric',
      minute: 'numeric',
    });
    formatters.set(timeZone, formatter);
  }
  const part: Record<string, number> = {};
  for (const { type, value } of formatter.formatToParts(now)) part[type] = Number(value);
  // The local wall time read as if it were UTC: its distance from the real moment is the zone's offset.
  const wall = Date.UTC(part.year, part.month - 1, part.day, part.hour, part.minute);
  const offset = Math.round((wall - Math.floor(now.getTime() / 60_000) * 60_000) / 60_000);
  return { day: new Date(wall).getUTCDay(), minutes: part.hour * 60 + part.minute, offset };
}

/** Minutes after midnight as `HH:MM`, wrapped into one day. */
function hhmm(minutes: number): string {
  const wrapped = ((minutes % MINUTES_PER_DAY) + MINUTES_PER_DAY) % MINUTES_PER_DAY;
  return `${String(Math.floor(wrapped / 60)).padStart(2, '0')}:${String(wrapped % 60).padStart(2, '0')}`;
}

/** The viewer's offset from UTC at `now`, in minutes east (the browser's time zone). */
const viewerOffsetAt = (now: Date): number => -now.getTimezoneOffset();

/**
 * Whether `exchange` is in its regular session at `now`, and that session in the viewer's time zone.
 * `viewerOffset` is the viewer's offset from UTC in minutes east; it defaults to the browser's.
 */
export function exchangeStatus(exchange: Exchange, now: Date, viewerOffset = viewerOffsetAt(now)): ExchangeStatus {
  const { day, minutes, offset } = localClock(exchange.timeZone, now);
  const shift = viewerOffset - offset;
  return {
    exchange,
    open: exchange.days.includes(day) && minutes >= exchange.open && minutes < exchange.close,
    session: `${hhmm(exchange.open + shift)}–${hhmm(exchange.close + shift)}`,
  };
}

/** Every exchange's status at `now`, in table order, with sessions in the viewer's time zone (see `exchangeStatus`). */
export function exchangeStatuses(now: Date, viewerOffset = viewerOffsetAt(now)): ExchangeStatus[] {
  return EXCHANGES.map((exchange) => exchangeStatus(exchange, now, viewerOffset));
}
