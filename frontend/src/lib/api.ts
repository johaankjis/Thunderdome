import type {
  ApiErrorBody,
  Bug,
  BugInput,
  EventList,
  CornerId,
  Export,
  ExportFiles,
  ExportList,
  Fight,
  FightEvent,
  FightInput,
  FightKind,
  FightList,
  FightStatus,
  Health,
  OwnerOptions,
  PrivateReview,
  Replay,
  ReviewInput,
  Scoreboard,
  ScoreboardKind,
} from '../types/api';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export function isSampleModeEnabled(): boolean {
  return import.meta.env.VITE_USE_SAMPLES === '1';
}

interface RequestOptions {
  method?: 'GET' | 'POST';
  token?: string;
  body?: unknown;
  signal?: AbortSignal;
}

async function requestJson<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', token, body, signal } = options;
  const headers: Record<string, string> = {
    Accept: 'application/json',
  };
  if (token) {
    headers['X-Thunderdome-Owner'] = token;
  }
  let serializedBody: string | undefined;
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    serializedBody = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: serializedBody,
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err;
    }
    throw new ApiError(
      0,
      'network_error',
      'Could not reach the Thunderdome API. Check that the server is running and try again.',
    );
  }

  let parsedBody: unknown = null;
  try {
    parsedBody = await response.json();
  } catch {
    parsedBody = null;
  }

  if (!response.ok) {
    const parsed = parsedBody as Partial<ApiErrorBody> | null;
    const code = parsed?.error?.code ?? `http_${response.status}`;
    const message =
      parsed?.error?.message ??
      (response.status === 404
        ? 'The requested resource was not found.'
        : `Request failed with status ${response.status}.`);
    throw new ApiError(response.status, code, message);
  }

  return parsedBody as T;
}

export async function getHealth(signal?: AbortSignal): Promise<Health> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    return samples.getSampleHealth();
  }
  return requestJson<Health>('/api/health', { signal });
}

export interface ListFightsParams {
  kind?: FightKind | '';
  status?: FightStatus | '';
  limit?: number;
}

export async function getFights(
  params: ListFightsParams = {},
  signal?: AbortSignal,
): Promise<FightList> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    return samples.getSampleFights(params);
  }

  const query = new URLSearchParams();
  if (params.kind) {
    query.set('kind', params.kind);
  }
  if (params.status) {
    query.set('status', params.status);
  }
  if (params.limit !== undefined) {
    query.set('limit', String(params.limit));
  }
  const suffix = query.toString() ? `?${query.toString()}` : '';
  return requestJson<FightList>(`/api/fights${suffix}`, { signal });
}

export async function getFight(id: string, signal?: AbortSignal): Promise<Fight> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    const fight = samples.getSampleFight(id);
    if (!fight) {
      throw new ApiError(404, 'not_found', 'No fight with that ID');
    }
    return fight;
  }
  return requestJson<Fight>(`/api/fights/${encodeURIComponent(id)}`, { signal });
}

export async function getFightEvents(
  id: string,
  after = 0,
  signal?: AbortSignal,
): Promise<EventList> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    const replay = samples.getSampleReplay(id);
    if (!replay) {
      throw new ApiError(404, 'not_found', 'No fight with that ID');
    }
    return { events: replay.events.filter((event) => event.id > after) };
  }
  return requestJson<EventList>(
    `/api/fights/${encodeURIComponent(id)}/events?after=${encodeURIComponent(String(after))}`,
    { signal },
  );
}

export async function getFightReplay(id: string, signal?: AbortSignal): Promise<Replay> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    const replay = samples.getSampleReplay(id);
    if (!replay) {
      throw new ApiError(404, 'not_found', 'No fight with that ID');
    }
    return replay;
  }
  return requestJson<Replay>(`/api/fights/${encodeURIComponent(id)}/replay`, { signal });
}

export async function getScoreboard(
  kind: ScoreboardKind,
  signal?: AbortSignal,
): Promise<Scoreboard> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    return samples.getSampleScoreboard(kind);
  }
  return requestJson<Scoreboard>(
    `/api/scoreboard?kind=${encodeURIComponent(kind)}`,
    { signal },
  );
}

// Owner-only endpoints. Token is sent only in the X-Thunderdome-Owner header.
export async function getOwnerOptions(
  token: string,
  signal?: AbortSignal,
): Promise<OwnerOptions> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    return samples.getSampleOwnerOptions();
  }
  return requestJson<OwnerOptions>('/api/owner/options', { token, signal });
}

export async function createBug(
  token: string,
  input: BugInput,
  signal?: AbortSignal,
): Promise<Bug> {
  if (isSampleModeEnabled()) {
    throw new ApiError(
      409,
      'live_fights_disabled',
      'Sample data mode cannot create bugs on a server.',
    );
  }
  return requestJson<Bug>('/api/bugs', { method: 'POST', token, body: input, signal });
}

export async function createFight(
  token: string,
  input: FightInput,
  signal?: AbortSignal,
): Promise<Fight> {
  if (isSampleModeEnabled()) {
    throw new ApiError(
      409,
      'live_fights_disabled',
      'Sample data mode cannot create fights on a server.',
    );
  }
  return requestJson<Fight>('/api/fights', { method: 'POST', token, body: input, signal });
}

export async function startFight(
  token: string,
  id: string,
  signal?: AbortSignal,
): Promise<Fight> {
  if (isSampleModeEnabled()) {
    throw new ApiError(
      409,
      'live_fights_disabled',
      'Sample data mode cannot start fights on a server.',
    );
  }
  return requestJson<Fight>(`/api/fights/${encodeURIComponent(id)}/start`, {
    method: 'POST',
    token,
    signal,
  });
}

export async function cancelFight(
  token: string,
  id: string,
  signal?: AbortSignal,
): Promise<Fight> {
  if (isSampleModeEnabled()) {
    throw new ApiError(
      409,
      'live_fights_disabled',
      'Sample data mode cannot cancel fights on a server.',
    );
  }
  return requestJson<Fight>(`/api/fights/${encodeURIComponent(id)}/cancel`, {
    method: 'POST',
    token,
    signal,
  });
}

export async function markNoContest(
  token: string,
  id: string,
  reason: string,
  signal?: AbortSignal,
): Promise<Fight> {
  if (isSampleModeEnabled()) {
    throw new ApiError(
      409,
      'live_fights_disabled',
      'Sample data mode cannot change fights on a server.',
    );
  }
  return requestJson<Fight>(`/api/fights/${encodeURIComponent(id)}/no-contest`, {
    method: 'POST',
    token,
    body: { reason },
    signal,
  });
}

export async function getPrivateReview(
  token: string,
  id: string,
  signal?: AbortSignal,
): Promise<PrivateReview> {
  return requestJson<PrivateReview>(`/api/owner/fights/${encodeURIComponent(id)}/review`, {
    token,
    signal,
  });
}

export async function ruleOnReview(
  token: string,
  id: string,
  input: ReviewInput,
  signal?: AbortSignal,
): Promise<Fight> {
  if (isSampleModeEnabled()) {
    throw new ApiError(
      409,
      'live_fights_disabled',
      'Sample data mode cannot change fights on a server.',
    );
  }
  return requestJson<Fight>(`/api/fights/${encodeURIComponent(id)}/review`, {
    method: 'POST',
    token,
    body: input,
    signal,
  });
}

export async function getOwnerExports(
  token: string,
  signal?: AbortSignal,
): Promise<ExportList> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    return samples.getSampleOwnerExports();
  }
  return requestJson<ExportList>('/api/owner/exports', { token, signal });
}

export function getExportFiles(token: string, fightId: string): Promise<ExportFiles> {
  return requestJson<ExportFiles>(`/api/owner/exports/${encodeURIComponent(fightId)}/files`, { token });
}

export function approveExport(token: string, fightId: string, manifestSha256: string): Promise<Export> {
  return requestJson<Export>(`/api/owner/exports/${encodeURIComponent(fightId)}/approve`, {
    method: 'POST',
    token,
    body: { manifest_sha256: manifestSha256 },
  });
}

/** The exact patch from the referee's private run folder. */
export async function getOriginalPatch(
  token: string,
  fightId: string,
  corner: CornerId,
): Promise<Blob> {
  const response = await fetch(
    `/api/owner/fights/${encodeURIComponent(fightId)}/patch/${corner}`,
    { headers: { 'X-Thunderdome-Owner': token } },
  );
  if (!response.ok) {
    throw new ApiError(
      response.status,
      `http_${response.status}`,
      response.status === 404
        ? 'This server does not have that patch. Look in the run folder of the referee.'
        : 'Could not get the patch. Try again.',
    );
  }
  return response.blob();
}

export async function liftExportHold(token: string, fightId: string): Promise<ExportList> {
  return requestJson<ExportList>(`/api/owner/exports/${encodeURIComponent(fightId)}/lift-hold`, {
    method: 'POST',
    token,
  });
}

export async function retryOwnerExport(
  token: string,
  fightId: string,
  signal?: AbortSignal,
): Promise<Export> {
  if (isSampleModeEnabled()) {
    throw new ApiError(
      409,
      'live_fights_disabled',
      'Sample data mode cannot retry exports on a server.',
    );
  }
  return requestJson<Export>(`/api/owner/exports/${encodeURIComponent(fightId)}/retry`, {
    method: 'POST',
    token,
    signal,
  });
}

export interface FightStreamCallbacks {
  onEvent: (event: FightEvent) => void;
  onEnd: () => void;
  onStatusChange: (state: 'connecting' | 'connected' | 'reconnecting' | 'closed') => void;
  onReconnectOpen?: () => void;
}

export function subscribeFightStream(
  fightId: string,
  initialAfterId: number,
  callbacks: FightStreamCallbacks,
): () => void {
  let closed = false;
  let lastEventId = initialAfterId;
  let reconnectAttempt = 0;
  let hasOpenedOnce = false;
  let source: EventSource | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

  const cleanupSource = () => {
    if (source) {
      source.close();
      source = null;
    }
  };

  const connect = () => {
    if (closed) {
      return;
    }
    cleanupSource();
    callbacks.onStatusChange(reconnectAttempt === 0 ? 'connecting' : 'reconnecting');

    const url = `/api/fights/${encodeURIComponent(fightId)}/events/stream?after=${encodeURIComponent(String(lastEventId))}`;
    const es = new EventSource(url);
    source = es;

    es.onopen = () => {
      if (closed) {
        return;
      }
      const isReconnect = hasOpenedOnce || reconnectAttempt > 0;
      hasOpenedOnce = true;
      reconnectAttempt = 0;
      callbacks.onStatusChange('connected');
      if (isReconnect) {
        callbacks.onReconnectOpen?.();
      }
    };

    es.addEventListener('fight_event', (raw) => {
      if (closed) {
        return;
      }
      const message = raw as MessageEvent<string>;
      try {
        const parsed = JSON.parse(message.data) as FightEvent;
        if (typeof parsed.id === 'number') {
          if (parsed.id <= lastEventId) {
            return;
          }
          lastEventId = parsed.id;
        } else if (message.lastEventId) {
          const parsedLastId = Number(message.lastEventId);
          if (Number.isFinite(parsedLastId) && parsedLastId > lastEventId) {
            lastEventId = parsedLastId;
          }
        }
        callbacks.onEvent(parsed);
      } catch {
        // Ignore malformed event payloads instead of crashing the stream.
      }
    });

    es.addEventListener('end', () => {
      if (closed) {
        return;
      }
      closed = true;
      cleanupSource();
      callbacks.onStatusChange('closed');
      callbacks.onEnd();
    });

    es.onerror = () => {
      if (closed) {
        return;
      }
      cleanupSource();
      callbacks.onStatusChange('reconnecting');
      const delayMs = Math.min(10000, 1000 * 2 ** reconnectAttempt);
      reconnectAttempt += 1;
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        connect();
      }, delayMs);
    };
  };

  connect();

  return () => {
    closed = true;
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    cleanupSource();
    callbacks.onStatusChange('closed');
  };
}
