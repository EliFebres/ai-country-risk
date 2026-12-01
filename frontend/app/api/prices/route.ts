// app/api/prices/route.ts
// GET /api/prices: the markets table with the latest quotes as JSON, refreshed every minute.

import { NextResponse } from 'next/server';
import { getMarketPrices } from '@/app/lib/worldmap/data';

/** The handler reads Postgres through `pg`, which needs Node. */
export const runtime = 'nodejs';

/** The current markets table. */
export async function GET(): Promise<NextResponse> {
  try {
    return NextResponse.json(await getMarketPrices());
  } catch (error) {
    console.error('GET /api/prices failed:', error instanceof Error ? error.message : error);
    return NextResponse.json({ error: 'the prices could not be read' }, { status: 500 });
  }
}
