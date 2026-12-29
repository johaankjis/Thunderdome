import type {
  ApiErrorBody,
  EventList,
  Fight,
  FightEvent,
  FightKind,
  FightList,
  FightStatus,
  Health,
  Replay,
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

async function fetchJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method: 'GET',
      headers: { Accept: 'application/json' },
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

  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  if (!response.ok) {
    const parsed = body as Partial<ApiErrorBody> | null;
    const code = parsed?.error?.code ?? `http_${response.status}`;
    const message =
      parsed?.error?.message ??
      (response.status === 404
        ? 'The requested resource was not found.'
        : `Request failed with status ${response.status}.`);
    throw new ApiError(response.status, code, message);
  }

  return body as T;
}

export async function getHealth(signal?: AbortSignal): Promise<Health> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    return samples.getSampleHealth();
  }
  return fetchJson<Health>('/api/health', signal);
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
  return fetchJson<FightList>(`/api/fights${suffix}`, signal);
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
  return fetchJson<Fight>(`/api/fights/${encodeURIComponent(id)}`, signal);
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
  return fetchJson<EventList>(
    `/api/fights/${encodeURIComponent(id)}/events?after=${encodeURIComponent(String(after))}`,
    signal,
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
  return fetchJson<Replay>(`/api/fights/${encodeURIComponent(id)}/replay`, signal);
}

export async function getScoreboard(
  kind: ScoreboardKind,
  signal?: AbortSignal,
): Promise<Scoreboard> {
  if (isSampleModeEnabled()) {
    const samples = await import('./samples');
    return samples.getSampleScoreboard(kind);
  }
  return fetchJson<Scoreboard>(
    `/api/scoreboard?kind=${encodeURIComponent(kind)}`,
    signal,
  );
}

export interface FightStreamCallbacks {
  onEvent: (event: FightEvent) => void;
  onEnd: () => void;
  onStatusChange: (state: 'connecting' | 'connected' | 'reconnecting' | 'closed') => void;
}

export function subscribeFightStream(
  fightId: string,
  initialAfterId: number,
  callbacks: FightStreamCallbacks,
): () => void {
  let closed = false;
  let lastEventId = initialAfterId;
  let reconnectAttempt = 0;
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
      reconnectAttempt = 0;
      callbacks.onStatusChange('connected');
    };

    es.addEventListener('fight_event', (raw) => {
      if (closed) {
        return;
      }
      const message = raw as MessageEvent<string>;
      try {
        const parsed = JSON.parse(message.data) as FightEvent;
        if (typeof parsed.id === 'number' && parsed.id > lastEventId) {
          lastEventId = parsed.id;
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
