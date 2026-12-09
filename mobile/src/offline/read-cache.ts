import type { Transport } from '@/api/client';
import { isOnline, reportServerReached } from '@/offline/network';
import { localStore } from '@/offline/store';

/**
 * Reads kept for offline use (api-rules.md Sync): the account, the active plans, the next
 * workout, the targets, and the exercises and foods the plans and logs use. Lists and
 * search are online-only.
 */
const CACHED = [
  /^\/users\/me$/,
  /^\/users\/me\/profile$/,
  /^\/training-plans\/active$/,
  /^\/sessions\/next$/,
  /^\/diet-plans\/active$/,
  /^\/nutrition\/targets$/,
  /^\/exercises\/\d+$/,
  /^\/foods\/\d+$/,
];

const PREFIX = 'get:';

/** The API path of a request: "https://host/api/v1/foods/3?x=1" -> "/foods/3" */
export function apiPath(url: string): string {
  const path = url.replace(/^[a-z]+:\/\/[^/]+/i, '').split('?')[0];
  return path.replace(/^\/api\/v1/, '');
}

const isCached = (request: Request) =>
  request.method === 'GET' && CACHED.some((pattern) => pattern.test(apiPath(request.url)));

/** The stored answer of a cached read, or null */
export async function cachedRead(path: string): Promise<{ status: number; body: string } | null> {
  const stored = await (await localStore()).getValue(PREFIX + path);
  return stored === null ? null : JSON.parse(stored);
}

function replay({ status, body }: { status: number; body: string }): Response {
  return new Response(status === 204 ? null : body, {
    status,
    headers: { 'Content-Type': 'application/json', 'X-Offline-Copy': '1' },
  });
}

/**
 * Wraps the transport: remembers each answer of a cached read (200, and 404 "no active plan")
 * and gives it back when the server cannot be reached, so plans open offline. Every request
 * also tells the connection state whether the server answered.
 */
export function withReadCache(send: Transport): Transport {
  return async (request) => {
    const cached = isCached(request);
    const path = apiPath(request.url);
    if (cached && !isOnline()) {
      const copy = await cachedRead(path).catch(() => null);
      if (copy) return replay(copy);
      // Known to be out of reach: fail at once instead of waiting for another timeout (a launch
      // without a server would otherwise wait once per read before showing "Cannot connect")
      throw new TypeError('The server is out of reach and this read is not kept on the phone');
    }
    let response: Response;
    try {
      response = await send(request);
    } catch (error) {
      reportServerReached(false);
      const copy = cached ? await cachedRead(path).catch(() => null) : null;
      if (copy) return replay(copy);
      throw error;
    }
    reportServerReached(true);
    if (cached && (response.ok || response.status === 404)) {
      // Stored in the background: a slow store never delays the answer
      const status = response.status;
      response
        .clone()
        .text()
        .then(async (body) => (await localStore()).setValue(PREFIX + path, JSON.stringify({ status, body })))
        .catch(() => undefined); // a read that cannot be stored is only missing offline
    }
    return response;
  };
}
