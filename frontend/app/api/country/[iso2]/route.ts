// app/api/country/[iso2]/route.ts
// GET /api/country/TR?week=YYYY-MM-DD: one country's Country Detail week as JSON; 404 when it is not rated.

import { NextResponse, type NextRequest } from 'next/server';
import { getCountrySnapshot } from '@/app/lib/country/data';

/** The handler reads Postgres through `pg`, which needs Node. */
export const runtime = 'nodejs';

/** The Country Detail snapshot of one country in the requested week. */
export async function GET(request: NextRequest, context: { params: Promise<{ iso2: string }> }): Promise<NextResponse> {
  const { iso2 } = await context.params;
  if (!/^[A-Za-z]{2}$/.test(iso2)) return NextResponse.json({ error: 'iso2 must be a two-letter country code' }, { status: 400 });
  const week = request.nextUrl.searchParams.get('week') ?? undefined;
  try {
    const snapshot = await getCountrySnapshot(iso2, week);
    if (snapshot === null) return NextResponse.json({ error: `${iso2.toUpperCase()} is not rated` }, { status: 404 });
    return NextResponse.json(snapshot);
  } catch (error) {
    console.error(`GET /api/country/${iso2} failed:`, error instanceof Error ? error.message : error);
    return NextResponse.json({ error: 'the country snapshot could not be read' }, { status: 500 });
  }
}
