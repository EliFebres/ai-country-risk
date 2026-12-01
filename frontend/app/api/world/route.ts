// app/api/world/route.ts
// GET /api/world?week=YYYY-MM-DD: one week of the World Map as JSON (the latest week without one).

import { NextResponse, type NextRequest } from 'next/server';
import { getWorldSnapshot } from '@/app/lib/worldmap/data';

/** The handler reads Postgres through `pg`, which needs Node. */
export const runtime = 'nodejs';

/** The World Map snapshot of the requested week. */
export async function GET(request: NextRequest): Promise<NextResponse> {
  const week = request.nextUrl.searchParams.get('week') ?? undefined;
  try {
    const snapshot = await getWorldSnapshot(week);
    if (snapshot === null) return NextResponse.json({ error: 'no week has been rated yet' }, { status: 404 });
    return NextResponse.json(snapshot);
  } catch (error) {
    console.error('GET /api/world failed:', error instanceof Error ? error.message : error);
    return NextResponse.json({ error: 'the world snapshot could not be read' }, { status: 500 });
  }
}
