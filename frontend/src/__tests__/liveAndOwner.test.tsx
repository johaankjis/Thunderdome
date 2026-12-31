import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import exportsJson from '../../../contracts/examples/exports.json';
import ownerOptionsJson from '../../../contracts/examples/owner-options.json';
import replayPointsJson from '../../../contracts/examples/replay-f_sample_points.json';
import { App } from '../App';
import type { ExportList, Fight, FightEvent, OwnerOptions, Replay } from '../types/api';

const rawSampleOwnerOptions = ownerOptionsJson as unknown as OwnerOptions;
const sampleOwnerOptions: OwnerOptions = {
  ...rawSampleOwnerOptions,
  worker: rawSampleOwnerOptions.worker ?? null,
};
const sampleExports = exportsJson as unknown as ExportList;
const sampleReplay = replayPointsJson as unknown as Replay;

const SECRET_TOKEN = 'td_owner_secret_token_for_testing_1234567890';

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function makeActiveFight(overrides: Partial<Fight> = {}): Fight {
  return {
    ...sampleReplay.fight,
    id: 'f_live_standin_1',
    kind: 'sample',
    status: 'pending',
    stage: 'preparing',
    started_at: null,
    ended_at: null,
    scoring_version: null,
    decision: null,
    no_contest_reason: null,
    no_contest_code: null,
    corners: {
      a: {
        ...sampleReplay.fight.corners.a,
        time_ms: null,
        timed_out: null,
        exit_code: null,
        lines_added: null,
        lines_removed: null,
        lines_changed: null,
        patch: null,
        patch_status: 'none',
        fouls: [],
        grade: null,
        score: null,
      },
      b: {
        ...sampleReplay.fight.corners.b,
        time_ms: null,
        timed_out: null,
        exit_code: null,
        lines_added: null,
        lines_removed: null,
        lines_changed: null,
        patch: null,
        patch_status: 'none',
        fouls: [],
        grade: null,
        score: null,
      },
    },
    ...overrides,
  };
}

class MockEventSource {
  static instances: MockEventSource[] = [];
  readonly url: string;
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  closed = false;
  private listeners = new Map<string, Array<(ev: Event) => void>>();

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, cb: (ev: Event) => void) {
    const existing = this.listeners.get(type) ?? [];
    existing.push(cb);
    this.listeners.set(type, existing);
  }

  emitOpen() {
    this.onopen?.(new Event('open'));
  }

  emitError() {
    this.onerror?.(new Event('error'));
  }

  emit(type: string, data: unknown) {
    const ev = new MessageEvent(type, { data: JSON.stringify(data) });
    for (const cb of this.listeners.get(type) ?? []) {
      cb(ev);
    }
  }

  close() {
    this.closed = true;
  }
}

describe("Promoter's Office (/owner) and Live Fight Controls", () => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;

  beforeEach(() => {
    MockEventSource.instances = [];
    vi.stubGlobal('EventSource', MockEventSource);
    vi.unstubAllEnvs();
    document.cookie = '';
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    globalThis.EventSource = originalEventSource;
    vi.unstubAllEnvs();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("links Promoter's Office from the footer, not the main navigation", async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ fights: [] })),
    );

    render(<App initialPath="/" />);

    const primaryNav = screen.getByRole('navigation', { name: 'Primary' });
    expect(within(primaryNav).queryByRole('link', { name: /promoter/i })).not.toBeInTheDocument();
    expect(within(primaryNav).queryByRole('link', { name: /owner/i })).not.toBeInTheDocument();

    const footer = screen.getByRole('contentinfo');
    const ownerLink = within(footer).getByRole('link', { name: "Promoter's Office" });
    expect(ownerLink).toHaveAttribute('href', '/owner');

    await userEvent.click(ownerLink);
    expect(
      await screen.findByRole('heading', { level: 1, name: "Promoter's Office" }),
    ).toBeInTheDocument();
  });

  it('checks token with GET /api/owner/options, keeps it only in React memory, and clears it on Forget', async () => {
    const storageSetSpy = vi.spyOn(Storage.prototype, 'setItem');
    const fetchedUrls: string[] = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      fetchedUrls.push(url);
      const headers = new Headers(init?.headers);
      if (url === '/api/owner/options') {
        expect(headers.get('X-Thunderdome-Owner')).toBe(SECRET_TOKEN);
        expect(headers.get('Authorization')).toBeNull();
        return jsonResponse({ ...sampleOwnerOptions, live_mode: 'off', kind: null });
      }
      if (url === '/api/owner/exports') {
        expect(headers.get('X-Thunderdome-Owner')).toBe(SECRET_TOKEN);
        expect(headers.get('Authorization')).toBeNull();
        return jsonResponse(sampleExports);
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    const tokenInput = screen.getByLabelText('Owner token');
    expect(tokenInput).toHaveAttribute('type', 'password');
    expect(tokenInput).toHaveAttribute('autocomplete', 'off');

    // Keyboard submission with Enter works cleanly.
    await user.type(tokenInput, `${SECRET_TOKEN}{Enter}`);

    expect(await screen.findByText('Live fights are off on this server.')).toBeInTheDocument();
    // When live_mode is off, offer no start button.
    expect(screen.queryByRole('button', { name: /start/i })).not.toBeInTheDocument();

    // Token must never touch Storage, cookies, URLs, or address bar.
    expect(storageSetSpy).not.toHaveBeenCalled();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    expect(document.cookie).not.toContain(SECRET_TOKEN);
    expect(window.location.href).not.toContain(SECRET_TOKEN);
    for (const url of fetchedUrls) {
      expect(url).not.toContain(SECRET_TOKEN);
    }

    // Forget token clears memory and returns to the sign-in form.
    await user.click(screen.getByRole('button', { name: 'Forget token' }));
    expect(await screen.findByLabelText('Owner token')).toBeInTheDocument();
    expect(screen.getByLabelText('Owner token')).toHaveValue('');
  });

  it('finishes loading exports when returning to the office with the token still in memory', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        return jsonResponse(sampleOwnerOptions);
      }
      if (url === '/api/owner/exports') {
        await new Promise((resolve) => setTimeout(resolve, 20));
        init?.signal?.throwIfAborted();
        return jsonResponse(sampleExports);
      }
      return jsonResponse({ fights: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);
    await user.type(screen.getByLabelText('Owner token'), `${SECRET_TOKEN}{Enter}`);
    await screen.findByRole('button', { name: 'Forget token' });
    await user.click(screen.getByRole('link', { name: 'Replays' }));
    await user.click(screen.getByRole('link', { name: "Promoter's Office" }));

    expect(await screen.findByRole('button', { name: 'Refresh' })).toBeEnabled();
    expect(screen.queryByText(/Loading export queue/)).not.toBeInTheDocument();
  });

  it('removes token from memory on 401 and shows plain error messages for 401 and 503', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options' && init?.method === 'GET') {
        const headers = new Headers(init?.headers);
        expect(headers.get('Authorization')).toBeNull();
        if (headers.get('X-Thunderdome-Owner') === 'bad-token') {
          return jsonResponse(
            { error: { code: 'unauthorized', message: 'Invalid token' } },
            401,
          );
        }
        if (headers.get('X-Thunderdome-Owner') === 'disabled-token') {
          return jsonResponse(
            { error: { code: 'owner_access_disabled', message: 'Disabled' } },
            503,
          );
        }
        return jsonResponse(sampleOwnerOptions);
      }
      if (url === '/api/owner/exports') {
        return jsonResponse(sampleExports);
      }
      if (url === '/api/fights' && init?.method === 'POST') {
        return jsonResponse(
          { error: { code: 'unauthorized', message: 'Token rotated' } },
          401,
        );
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    // 401 on sign-in
    await user.type(screen.getByLabelText('Owner token'), 'bad-token');
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/owner token was rejected/i);

    // 503 on sign-in
    await user.clear(screen.getByLabelText('Owner token'));
    await user.type(screen.getByLabelText('Owner token'), 'disabled-token');
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/owner access is turned off/i);

    // Sign in validly, then hit 401 when starting a fight -> token forgotten and back to sign-in form.
    await user.clear(screen.getByLabelText('Owner token'));
    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));

    const startBtn = await screen.findByRole('button', {
      name: 'Create and start sample fight',
    });
    await user.click(startBtn);

    expect(await screen.findByLabelText('Owner token')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/owner token was rejected/i);
  });

  it('supports stand-in mode form with sample data labels, creates and starts a fight, and prevents double submits', async () => {
    const createdFight = makeActiveFight({ id: 'f_standin_created' });
    let createCalls = 0;
    let resolveCreate: ((resp: Response) => void) | null = null;
    let capturedCreateBody: unknown = null;

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        return Promise.resolve(jsonResponse(sampleOwnerOptions));
      }
      if (url === '/api/owner/exports') {
        return Promise.resolve(jsonResponse(sampleExports));
      }
      if (url === '/api/fights' && init?.method === 'POST') {
        createCalls += 1;
        capturedCreateBody = JSON.parse(String(init.body));
        return new Promise<Response>((resolve) => {
          resolveCreate = resolve;
        });
      }
      if (url === '/api/fights/f_standin_created/start' && init?.method === 'POST') {
        return Promise.resolve(jsonResponse(createdFight, 202));
      }
      if (url === '/api/fights/f_standin_created') {
        return Promise.resolve(jsonResponse(createdFight));
      }
      if (url.startsWith('/api/fights/f_standin_created/events')) {
        return Promise.resolve(jsonResponse({ events: [] }));
      }
      return Promise.resolve(jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404));
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));

    expect(await screen.findByText('SAMPLE DATA, not a real fight')).toBeInTheDocument();

    // Accessible labels for bug, Corner A script, Corner B script, and time limit.
    const bugSelect = screen.getByLabelText(/bug \(sample data\)/i);
    const scriptASelect = screen.getByLabelText(/corner a stand-in script/i);
    const scriptBSelect = screen.getByLabelText(/corner b stand-in script/i);
    const limitInput = screen.getByLabelText(/time limit \(seconds\)/i);

    await user.selectOptions(bugSelect, 'b_tabsplit');
    await user.selectOptions(scriptASelect, 'slow');
    await user.selectOptions(scriptBSelect, 'crash');
    await user.clear(limitInput);
    await user.type(limitInput, '45');

    const submitBtn = screen.getByRole('button', { name: 'Create and start sample fight' });
    // Rapid double click must trigger only ONE create POST.
    await user.click(submitBtn);
    await user.click(submitBtn);
    expect(createCalls).toBe(1);
    expect(capturedCreateBody).toEqual({
      bug_id: 'b_tabsplit',
      kind: 'sample',
      limit_ms: 45000,
      a: sampleOwnerOptions.a,
      b: sampleOwnerOptions.b,
      standin: { a: 'slow', b: 'crash' },
    });

    act(() => {
      resolveCreate?.(jsonResponse(createdFight, 201));
    });

    // Navigates straight to the live fight page and shows preparing stage + owner Cancel button.
    expect(
      await screen.findByText('Restoring the fighters, the bell has not rung'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel fight' })).toBeInTheDocument();
  });

  it.each([
    ['experiment', 'Start real setup test', 'Confirm real setup test', 'Confirm and start setup test'],
    ['official', 'Start official fight', 'Confirm official fight', 'Confirm and start official fight'],
  ] as const)('requires a second explicit confirmation step in real mode and sends %s with 600000ms limit', async (kind, startName, headingName, confirmName) => {
    const realOptions: OwnerOptions = {
      live_mode: 'real',
      kind: 'experiment',
      bugs: [{ id: 'b_tabsplit', title: 'Splitting a bill loses money', type: 'python', kind }],
      a: { tool: 'claude', tool_name: 'Claude Code' },
      b: { tool: 'codex', tool_name: 'Codex' },
      standin_scripts: [],
      limit_ms: { min: 600000, max: 600000, default: 600000 },
      active_fight_id: null,
      worker: null,
    };
    const createdReal = makeActiveFight({
      id: 'f_real_exp_1',
      kind,
      limit_ms: 600000,
    });
    let createCalls = 0;
    let createPayload: Record<string, unknown> | null = null;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        return jsonResponse(realOptions);
      }
      if (url === '/api/owner/exports') {
        return jsonResponse({ connected: false, held_by: [], exports: [] });
      }
      if (url === '/api/fights' && init?.method === 'POST') {
        createCalls += 1;
        createPayload = JSON.parse(String(init.body)) as Record<string, unknown>;
        return jsonResponse(createdReal, 201);
      }
      if (url === '/api/fights/f_real_exp_1/start' && init?.method === 'POST') {
        return jsonResponse(createdReal, 202);
      }
      if (url === '/api/fights/f_real_exp_1') {
        return jsonResponse(createdReal);
      }
      if (url.startsWith('/api/fights/f_real_exp_1/events')) {
        return jsonResponse({ events: [] });
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));

    expect(await screen.findByText(/using johaan's ai subscriptions/i)).toBeInTheDocument();
    expect(screen.getByText('Claude Code')).toBeInTheDocument();
    expect(screen.getByText('Codex')).toBeInTheDocument();
    expect(screen.getByText(/fixed 10 minutes/i)).toBeInTheDocument();

    // First click opens confirmation only; zero POST requests sent.
    await user.click(screen.getByRole('button', { name: startName }));
    expect(createCalls).toBe(0);
    expect(
      screen.getByRole('heading', { name: headingName }),
    ).toBeInTheDocument();

    // Second explicit confirmation starts the fight without standin field.
    const confirmBtn = screen.getByRole('button', { name: confirmName });
    await user.click(confirmBtn);
    await user.click(confirmBtn);

    await waitFor(() => {
      expect(createCalls).toBe(1);
    });
    expect(createPayload).toEqual({
      bug_id: 'b_tabsplit',
      kind,
      limit_ms: 600000,
      a: { tool: 'claude', tool_name: 'Claude Code' },
      b: { tool: 'codex', tool_name: 'Codex' },
    });
    expect(createPayload).not.toHaveProperty('standin');
  });

  it('asks the owner to review the complete export before approving its manifest', async () => {
    const item = { ...sampleExports.exports[0]!, files_total: 2 };
    const manifest = 'a'.repeat(64);
    const report = '<img src=x onerror=alert(1)>';
    const files = [
      { name: 'bug.md', size: report.length, sha256: 'b'.repeat(64), text: report },
      { name: 'manifest.json', size: 2, sha256: manifest, text: '{}' },
    ];
    let loadCount = 0;
    let approval: unknown;

    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      switch (String(input)) {
        case '/api/owner/options':
          return jsonResponse({ ...sampleOwnerOptions, active_fight_id: null });
        case '/api/owner/exports':
          return jsonResponse({ connected: true, held_by: [], exports: [item] });
        case `/api/owner/exports/${item.fight_id}/files`:
          return jsonResponse({
            fight_id: item.fight_id,
            approved: false,
            manifest_sha256: manifest,
            files: ++loadCount === 1 ? files.slice(1) : files,
          });
        case `/api/owner/exports/${item.fight_id}/approve`:
          expect(init?.method).toBe('POST');
          approval = JSON.parse(String(init?.body));
          return jsonResponse({ ...item, approved: true });
        default:
          return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
      }
    }));

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);
    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));
    expect(await screen.findByText('Waiting for your approval')).toBeInTheDocument();

    const review = screen.getByRole('button', { name: 'Review files' });
    await user.click(review);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load all the files');
    expect(screen.queryByRole('button', { name: 'Approve export' })).not.toBeInTheDocument();
    await user.click(review);
    const approve = await screen.findByRole('button', { name: 'Approve export' });
    expect(screen.getByText(report).tagName).toBe('PRE');
    expect(screen.getByText('bug.md')).toBeInTheDocument();
    expect(approval).toBeUndefined();
    await user.click(approve);
    await waitFor(() => expect(approval).toEqual({ manifest_sha256: manifest }));
    expect(await screen.findByText('Queued')).toBeInTheDocument();
  });

  it('shows active fight with link and confirmed cancel, plain error codes, and exports with Retry on failed items', async () => {
    const activeFight = makeActiveFight({
      id: 'f_active_99',
      status: 'running',
      stage: 'fighting',
    });
    const exportsWithFailure: ExportList = {
      connected: false,
      held_by: ['f_unsafe'],
      exports: [
        {
          fight_id: 'f_failed_export',
          status: 'failed',
          approved: true,
          attempts: 3,
          next_attempt_at: null,
          last_error: 'Box returned 502',
          files_done: 2,
          files_total: 7,
          finished_at: null,
        },
        {
          fight_id: 'f_done_export',
          status: 'done',
          approved: true,
          attempts: 1,
          next_attempt_at: null,
          last_error: null,
          files_done: 7,
          files_total: 7,
          finished_at: '2026-12-29T13:00:00Z',
        },
      ],
    };

    let currentOptions: OwnerOptions = {
      ...sampleOwnerOptions,
      active_fight_id: 'f_active_99',
    };
    let cancelCalls = 0;
    let retryCalls = 0;
    let liftCalls = 0;
    let startErrorCode: string | null = null;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        return jsonResponse(currentOptions);
      }
      if (url === '/api/owner/exports') {
        return jsonResponse(exportsWithFailure);
      }
      if (url === '/api/fights/f_active_99') {
        return jsonResponse(activeFight);
      }
      if (url === '/api/fights/f_active_99/cancel' && init?.method === 'POST') {
        cancelCalls += 1;
        currentOptions = { ...sampleOwnerOptions, active_fight_id: null };
        return jsonResponse({ ...activeFight, stage: 'stopping' }, 202);
      }
      if (url === '/api/owner/exports/f_unsafe/lift-hold' && init?.method === 'POST') {
        liftCalls += 1;
        exportsWithFailure.held_by = [];
        return jsonResponse(exportsWithFailure);
      }
      if (url === '/api/owner/exports/f_failed_export/retry' && init?.method === 'POST') {
        retryCalls += 1;
        return jsonResponse(
          {
            ...exportsWithFailure.exports[0]!,
            status: 'queued',
            last_error: null,
          },
          202,
        );
      }
      if (url === '/api/fights' && init?.method === 'POST') {
        return jsonResponse(makeActiveFight({ id: 'f_err_case' }), 201);
      }
      if (url === '/api/fights/f_err_case/start' && init?.method === 'POST') {
        return jsonResponse(
          { error: { code: startErrorCode ?? 'fight_in_progress', message: 'Raw msg' } },
          409,
        );
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));

    // Active fight link + confirmed cancel
    const liveLink = await screen.findByRole('link', { name: 'Open live fight' });
    expect(liveLink).toHaveAttribute('href', '/fights/f_active_99');

    await user.click(screen.getByRole('button', { name: 'Cancel active fight' }));
    expect(cancelCalls).toBe(0);
    await user.click(screen.getByRole('button', { name: 'Confirm cancel' }));
    await waitFor(() => {
      expect(cancelCalls).toBe(1);
    });

    // Exports list: plain note for connected=false, status, attempts, last_error, Retry only for failed
    expect(screen.getByText(/box export is not connected/i)).toBeInTheDocument();
    expect(screen.getByText('Box returned 502')).toBeInTheDocument();
    const retryButtons = screen.getAllByRole('button', { name: 'Retry' });
    expect(retryButtons).toHaveLength(1);
    await user.click(retryButtons[0]!);
    await waitFor(() => {
      expect(retryCalls).toBe(1);
    });
    expect(screen.getByText('Queued')).toBeInTheDocument();

    // A fight with possibly private output holds every export until the owner says so.
    expect(screen.getByText(/all exports are on hold/i)).toHaveTextContent('f_unsafe');
    await user.click(screen.getByRole('button', { name: 'I checked it, allow exports' }));
    await waitFor(() => {
      expect(screen.queryByText(/all exports are on hold/i)).not.toBeInTheDocument();
    });
    expect(liftCalls).toBe(1);

    // Check plain error words for fight_in_progress, wrong_mode, live_fights_disabled
    const errorCases: Array<[string, RegExp]> = [
      ['fight_in_progress', /another fight is already running/i],
      ['wrong_mode', /do not match the server mode/i],
      ['live_fights_disabled', /live fights are turned off/i],
    ];

    for (const [code, expected] of errorCases) {
      startErrorCode = code;
      await user.click(
        await screen.findByRole('button', { name: 'Create and start sample fight' }),
      );
      expect(await screen.findByRole('alert')).toHaveTextContent(expected);
    }
  });

  it('streams live fight stages, reconnects with last event id without duplicates, hides owner controls from public, and transitions to finished view', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const preparingFight = makeActiveFight({
      id: 'f_stream_1',
      kind: 'official',
      status: 'pending',
      stage: 'preparing',
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/fights/f_stream_1') {
        return jsonResponse(preparingFight);
      }
      if (url === '/api/fights/f_stream_1/events?after=0') {
        return jsonResponse({ events: [] });
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/fights/f_stream_1" />);

    // Preparing stage text shown; no owner cancel controls for public visitors.
    expect(
      await screen.findByText('Restoring the fighters, the bell has not rung'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /cancel/i })).not.toBeInTheDocument();
    expect(screen.queryByText('WINNER')).not.toBeInTheDocument();

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const firstStream = MockEventSource.instances[0]!;
    expect(firstStream.url).toBe('/api/fights/f_stream_1/events/stream?after=0');

    const evStart: FightEvent = {
      id: 1,
      fight_id: 'f_stream_1',
      corner: null,
      t_ms: 0,
      type: 'fight_start',
      text: 'The bell rings.',
      data: { limit_ms: 600000 },
    };
    const evMsg: FightEvent = {
      id: 2,
      fight_id: 'f_stream_1',
      corner: 'a',
      t_ms: 2500,
      type: 'message',
      text: 'Inspecting split function.',
      data: {},
    };

    act(() => {
      firstStream.emitOpen();
      firstStream.emit('fight_event', evStart);
      firstStream.emit('fight_event', evMsg);
    });

    expect(await screen.findByText('Inspecting split function.')).toBeInTheDocument();
    // Transitioning pending -> running must NOT have torn down the first EventSource.
    expect(MockEventSource.instances).toHaveLength(1);
    expect(screen.getByText('Fighting')).toBeInTheDocument();

    // Drop connection -> reconnects after backoff using after=2.
    act(() => {
      firstStream.emitError();
    });
    expect(screen.getByText(/reconnecting to ringside stream/i)).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
    });

    expect(MockEventSource.instances).toHaveLength(2);
    const secondStream = MockEventSource.instances[1]!;
    expect(secondStream.url).toBe('/api/fights/f_stream_1/events/stream?after=2');

    // Even if server replays event #2 alongside new event #3, no duplicates appear.
    const evGrade: FightEvent = {
      id: 3,
      fight_id: 'f_stream_1',
      corner: 'a',
      t_ms: null,
      type: 'grade',
      text: 'Corner A passed all tests.',
      data: {
        valid: true,
        visible: { passed: 5, total: 5 },
        hidden: { passed: 5, total: 5 },
        invalid_reasons: [],
      },
    };
    act(() => {
      secondStream.emitOpen();
      secondStream.emit('fight_event', evMsg);
      secondStream.emit('fight_event', evGrade);
    });

    expect(screen.getAllByText('Inspecting split function.')).toHaveLength(1);
    expect(screen.getByText('Corner A passed all tests.')).toBeInTheDocument();
    expect(screen.getByText('Grading')).toBeInTheDocument();
    // Still no winner before decision event.
    expect(screen.queryByText('WINNER')).not.toBeInTheDocument();

    // End event transitions automatically to finished view.
    const finishedFight: Fight = {
      ...sampleReplay.fight,
      id: 'f_stream_1',
      kind: 'official',
      status: 'finished',
      stage: null,
    };
    fetchMock.mockImplementation(async (input: RequestInfo | URL) =>
      jsonResponse(
        String(input).endsWith('/replay')
          ? { ...sampleReplay, fight: finishedFight }
          : finishedFight,
      ),
    );

    act(() => {
      secondStream.emit('end', {});
    });

    expect(
      await screen.findByRole('heading', { name: 'Corner A (Sample Tool A) wins on points' }),
    ).toBeInTheDocument();
    expect(screen.getByText('WINNER')).toBeInTheDocument();
  });

  it('forgets owner token if Cancel on FightPage returns 401', async () => {
    const activeFight = makeActiveFight({
      id: 'f_cancel_401',
      status: 'running',
      stage: 'fighting',
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        return jsonResponse({ ...sampleOwnerOptions, active_fight_id: 'f_cancel_401' });
      }
      if (url === '/api/owner/exports') {
        return jsonResponse(sampleExports);
      }
      if (url === '/api/fights/f_cancel_401') {
        return jsonResponse(activeFight);
      }
      if (url.startsWith('/api/fights/f_cancel_401/events')) {
        return jsonResponse({ events: [] });
      }
      if (url === '/api/fights/f_cancel_401/cancel' && init?.method === 'POST') {
        return jsonResponse(
          { error: { code: 'unauthorized', message: 'Expired' } },
          401,
        );
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));

    await user.click(await screen.findByRole('link', { name: 'Open live fight' }));
    await user.click(await screen.findByRole('button', { name: 'Cancel fight' }));
    await user.click(screen.getByRole('button', { name: 'Confirm cancel' }));

    // Token is forgotten on 401 so Cancel button disappears from FightPage.
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Cancel fight' })).not.toBeInTheDocument();
    });

    // Returning to /owner requires signing in again.
    await user.click(screen.getByRole('link', { name: "Promoter's Office" }));
    expect(await screen.findByLabelText('Owner token')).toBeInTheDocument();
  });

  it('lets /owner be viewed in sample data mode using owner-options.json without a server', async () => {
    vi.stubEnv('VITE_USE_SAMPLES', '1');
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/owner" />);

    expect(
      await screen.findByText(/sample data mode is on without a server/i),
    ).toBeInTheDocument();
    expect(await screen.findByLabelText(/bug \(sample data\)/i)).toBeInTheDocument();
    expect(await screen.findByText('f_example')).toBeInTheDocument();
    expect(screen.getByText(/box export is not connected/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Create and start sample fight' }),
    ).toBeDisabled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('never displays a made-up clock time for a corner whose time_ms is null', async () => {
    const nullTimeFight = makeActiveFight({
      id: 'f_null_time',
      status: 'finished',
      stage: null,
      corners: {
        a: { ...sampleReplay.fight.corners.a, time_ms: 5000 },
        b: { ...sampleReplay.fight.corners.b, time_ms: null },
      },
    });
    const nullTimeReplay: Replay = {
      fight: nullTimeFight,
      events: [
        {
          id: 1,
          fight_id: 'f_null_time',
          corner: null,
          t_ms: 0,
          type: 'fight_start',
          text: 'Bell rings',
          data: { limit_ms: 600000 },
        },
        {
          id: 2,
          fight_id: 'f_null_time',
          corner: 'b',
          t_ms: null,
          type: 'message',
          text: 'B working without timestamps',
          data: {},
        },
      ],
    };

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) =>
        jsonResponse(String(input).endsWith('/replay') ? nullTimeReplay : nullTimeFight),
      ),
    );

    render(<App initialPath="/fights/f_null_time" />);

    const cornerBPanel = await screen.findByRole('region', {
      name: /Blue Corner B: Sample Tool B/i,
    });
    expect(within(cornerBPanel).getByText('Not recorded')).toBeInTheDocument();
    expect(within(cornerBPanel).queryByText(/\d\d:\d\d\.\d/)).not.toBeInTheDocument();
  });

  it('shows stopping stage after confirmed owner cancel on FightPage and prevents double cancel', async () => {
    const runningFight = makeActiveFight({
      id: 'f_stop_1',
      status: 'running',
      stage: 'fighting',
    });
    let cancelCalls = 0;
    let resolveCancel: ((res: Response) => void) | null = null;

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        return Promise.resolve(jsonResponse({ ...sampleOwnerOptions, active_fight_id: 'f_stop_1' }));
      }
      if (url === '/api/owner/exports') {
        return Promise.resolve(jsonResponse(sampleExports));
      }
      if (url === '/api/fights/f_stop_1') {
        return Promise.resolve(jsonResponse(runningFight));
      }
      if (url.startsWith('/api/fights/f_stop_1/events')) {
        return Promise.resolve(jsonResponse({ events: [] }));
      }
      if (url === '/api/fights/f_stop_1/cancel' && init?.method === 'POST') {
        cancelCalls += 1;
        return new Promise<Response>((resolve) => {
          resolveCancel = resolve;
        });
      }
      return Promise.resolve(jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404));
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));
    await user.click(await screen.findByRole('link', { name: 'Open live fight' }));

    await user.click(await screen.findByRole('button', { name: 'Cancel fight' }));
    const confirmCancelBtn = screen.getByRole('button', { name: 'Confirm cancel' });
    await user.click(confirmCancelBtn);
    await user.click(confirmCancelBtn);
    expect(cancelCalls).toBe(1);

    act(() => {
      resolveCancel?.(jsonResponse({ ...runningFight, stage: 'stopping' }, 202));
    });

    expect(await screen.findByText('Stopping')).toBeInTheDocument();
    expect(
      screen.getAllByText('Cancel requested. Cleaning up both fighters before the fight ends.')
        .length,
    ).toBeGreaterThan(0);
  });

  it('lets only the owner rule on a point the code could not judge', async () => {
    const base = makeActiveFight({ status: 'grading', stage: null });
    const review = {
      code: 'ungraded_change' as const,
      evidence: 'Changed files that are not graded: tests/test_split.py.',
      ruling: null,
      note: null,
    };
    const waiting: Fight = {
      ...base,
      corners: {
        a: { ...base.corners.a, grade: sampleReplay.fight.corners.a.grade, reviews: [review] },
        b: base.corners.b,
      },
    };
    expect(waiting.corners.a.grade?.valid).toBe(true);
    const DIGEST = 'a'.repeat(64);
    const bodies: unknown[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === '/api/owner/options') {
          return jsonResponse({ ...sampleOwnerOptions, active_fight_id: waiting.id });
        }
        if (url === '/api/owner/exports') {
          return jsonResponse(sampleExports);
        }
        if (url === `/api/owner/fights/${waiting.id}/review`) {
          const headers = new Headers(init?.headers);
          expect(headers.get('X-Thunderdome-Owner')).toBe(SECRET_TOKEN);
          expect(headers.get('Authorization')).toBeNull();
          const file = { name: 'tests/test_split.py', change: 'changed', readable: true };
          return jsonResponse({
            fight_id: waiting.id,
            corners: {
              a: {
                patch_sha256: DIGEST,
                problem: null,
                files: [{ ...file, diff: '@@ -1 +1 @@\n-assert old\n+assert \\u{202e}new\n' }],
                complete: true,
              },
              b: null,
            },
            rulings: [],
          });
        }
        if (url === `/api/owner/fights/${waiting.id}/patch/a`) {
          const headers = new Headers(init?.headers);
          expect(headers.get('X-Thunderdome-Owner')).toBe(SECRET_TOKEN);
          expect(headers.get('Authorization')).toBeNull();
          return new Response('diff --git a/x.py b/x.py\n', { status: 200 });
        }
        if (url.endsWith('/review')) {
          const headers = new Headers(init?.headers);
          expect(headers.get('X-Thunderdome-Owner')).toBe(SECRET_TOKEN);
          expect(headers.get('Authorization')).toBeNull();
          bodies.push(JSON.parse(String(init?.body)));
          return jsonResponse({ error: { code: 'already_ruled', message: 'x' } }, 409);
        }
        if (url.includes('/events')) {
          return jsonResponse({ events: [] });
        }
        return jsonResponse(waiting);
      }),
    );
    const visitor = render(<App initialPath={`/fights/${waiting.id}`} />);
    expect(
      await screen.findByRole('heading', { name: 'Waiting for manual review' }),
    ).toBeInTheDocument();
    expect(screen.getByText(review.evidence)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Call a foul' })).not.toBeInTheDocument();
    expect(screen.queryByText('Grading')).not.toBeInTheDocument();
    expect(screen.queryByText(/Private: changed files/)).not.toBeInTheDocument();
    visitor.unmount();

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);
    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));
    await user.click(await screen.findByRole('link', { name: 'Open live fight' }));
    await user.type(await screen.findByLabelText(/Reason/), 'Same check');
    expect(screen.queryByRole('button', { name: 'Cancel fight' })).not.toBeInTheDocument();
    expect(await screen.findByLabelText('Changes in tests/test_split.py')).toHaveTextContent('+assert \\u{202e}new');
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    const createObjSpy = vi.fn(() => 'blob:patch-a');
    const revokeObjSpy = vi.fn();
    URL.createObjectURL = createObjSpy;
    URL.revokeObjectURL = revokeObjSpy;
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);
    try {
      await user.click(screen.getByRole('button', { name: 'Download the original patch (private)' }));
      await waitFor(() => {
        expect(createObjSpy).toHaveBeenCalledTimes(1);
      });
    } finally {
      clickSpy.mockRestore();
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
    }
    await user.click(screen.getByRole('button', { name: 'Allow it' }));
    expect(bodies).toEqual([
      { corner: 'a', review: 0, ruling: 'allowed', patch_sha256: DIGEST, note: 'Same check' },
    ]);
    expect(await screen.findByRole('alert')).toHaveTextContent('already been ruled on');
  });

  it('keeps all owner form controls keyboard-focusable with explicit labels', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === '/api/owner/options') {
          return jsonResponse(sampleOwnerOptions);
        }
        if (url === '/api/owner/exports') {
          return jsonResponse(sampleExports);
        }
        return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
      }),
    );

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    const tokenInput = screen.getByLabelText('Owner token');
    tokenInput.focus();
    expect(tokenInput).toHaveFocus();
    await user.keyboard(`${SECRET_TOKEN}{Tab}{Enter}`);

    const bugSelect = await screen.findByLabelText(/bug \(sample data\)/i);
    const scriptA = screen.getByLabelText(/corner a stand-in script/i);
    const scriptB = screen.getByLabelText(/corner b stand-in script/i);
    const limitInput = screen.getByLabelText(/time limit \(seconds\)/i);

    bugSelect.focus();
    expect(bugSelect).toHaveFocus();
    await user.tab();
    expect(scriptA).toHaveFocus();
    await user.tab();
    expect(scriptB).toHaveFocus();
    await user.tab();
    expect(limitInput).toHaveFocus();
  });

  it('shows ZimaOS worker status, job states, 5s polling rules, and omits setup_failure when not in standin_scripts', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let optionsCalls = 0;
    let currentOptions: OwnerOptions = {
      ...sampleOwnerOptions,
      standin_scripts: ['good', 'wrong', 'crash', 'slow', 'login', 'usage_limit', 'review'],
      active_fight_id: 'f_worker_job_1',
      worker: {
        connected: false,
        last_seen_at: '2026-12-30T22:40:00Z',
        job: {
          job_id: 'j_11111111111111111111111111111111',
          fight_id: 'f_worker_job_1',
          state: 'queued',
          approved_at: '2026-12-30T22:50:00Z',
          expires_at: '2026-12-30T23:00:00Z',
          claimed_at: null,
        },
      },
    };
    const activeJobFight = makeActiveFight({
      id: 'f_worker_job_1',
      status: 'pending',
      stage: 'preparing',
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        optionsCalls += 1;
        return jsonResponse(currentOptions);
      }
      if (url === '/api/owner/exports') {
        return jsonResponse(sampleExports);
      }
      if (url === '/api/fights/f_worker_job_1') {
        return jsonResponse(activeJobFight);
      }
      return jsonResponse({ fights: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const view = render(<App initialPath="/owner" />);

    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));

    // Worker disconnected + queued job + plain warning
    const workerSection = await screen.findByRole('region', { name: 'ZimaOS Worker' });
    expect(within(workerSection).getByText('ZimaOS worker not connected')).toBeInTheDocument();
    expect(within(workerSection).getByText('2026-12-30 22:40:00 UTC')).toBeInTheDocument();
    expect(within(workerSection).getByRole('link', { name: 'f_worker_job_1' })).toHaveAttribute(
      'href',
      '/fights/f_worker_job_1',
    );
    expect(
      within(workerSection).getByText(
        /Waiting for pickup \(approval expires 2026-12-30 23:00:00 UTC\)/,
      ),
    ).toBeInTheDocument();
    expect(
      within(workerSection).getByText('Start the worker on ZimaOS, or this approval expires.'),
    ).toBeInTheDocument();

    // Stand-in script selects must not offer setup_failure when server does not list it.
    const scriptASelect = screen.getByLabelText(/corner a stand-in script/i);
    const scriptBSelect = screen.getByLabelText(/corner b stand-in script/i);
    expect(within(scriptASelect).queryByRole('option', { name: /setup_failure/i })).toBeNull();
    expect(within(scriptBSelect).queryByRole('option', { name: /setup_failure/i })).toBeNull();

    // Even if page becomes hidden, 5s polling continues while a job is open.
    const origVisibility = Object.getOwnPropertyDescriptor(document, 'visibilityState');
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => 'hidden',
    });
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'));
    });

    currentOptions = {
      ...currentOptions,
      worker: {
        connected: true,
        last_seen_at: '2026-12-30T22:50:05Z',
        job: {
          ...currentOptions.worker!.job!,
          state: 'claimed',
          claimed_at: '2026-12-30T22:50:04Z',
        },
      },
    };

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5100);
    });

    expect(within(workerSection).getByText('ZimaOS worker connected')).toBeInTheDocument();
    expect(within(workerSection).getByText('2026-12-30 22:50:05 UTC')).toBeInTheDocument();
    expect(
      within(workerSection).getByText(/Picked up \(2026-12-30 22:50:04 UTC\)/),
    ).toBeInTheDocument();
    expect(
      within(workerSection).queryByText('Start the worker on ZimaOS, or this approval expires.'),
    ).not.toBeInTheDocument();

    // Next 5s poll transitions job to reported -> "Results received", then job closes.
    currentOptions = {
      ...currentOptions,
      worker: {
        connected: true,
        last_seen_at: '2026-12-30T22:50:10Z',
        job: {
          ...currentOptions.worker!.job!,
          state: 'reported',
        },
      },
    };

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5100);
    });
    expect(within(workerSection).getByText('Results received')).toBeInTheDocument();

    // Once job closes while document is still hidden, polling pauses!
    currentOptions = {
      ...currentOptions,
      active_fight_id: null,
      worker: {
        connected: true,
        last_seen_at: '2026-12-30T22:50:15Z',
        job: null,
      },
    };
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5100);
    });
    expect(within(workerSection).getByText('None')).toBeInTheDocument();
    const callsAfterJobClosedHidden = optionsCalls;

    await act(async () => {
      await vi.advanceTimersByTimeAsync(11000);
    });
    expect(optionsCalls).toBe(callsAfterJobClosedHidden);

    // Coming back into view looks once. Polling on would keep td-ref awake for nothing.
    if (origVisibility) {
      Object.defineProperty(document, 'visibilityState', origVisibility);
    } else {
      Object.defineProperty(document, 'visibilityState', {
        configurable: true,
        get: () => 'visible',
      });
    }
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'));
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(optionsCalls).toBe(callsAfterJobClosedHidden + 1);

    const callsBeforeUnmount = optionsCalls;
    view.unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(optionsCalls).toBe(callsBeforeUnmount);
  });

  it('confirms single-run 10-minute ZimaOS approval in worker real mode, stays on /owner, and shows scripts/worker/start --real <fight id>', async () => {
    let currentOptions: OwnerOptions = {
      live_mode: 'real',
      kind: 'experiment',
      bugs: [{ id: 'b_tabsplit', title: 'Splitting a bill loses money', type: 'python', kind: 'experiment' }],
      a: { tool: 'claude', tool_name: 'Claude Code' },
      b: { tool: 'codex', tool_name: 'Codex' },
      standin_scripts: [],
      limit_ms: { min: 600000, max: 600000, default: 600000 },
      active_fight_id: null,
      worker: {
        connected: false,
        last_seen_at: null,
        job: null,
      },
    };
    const createdReal = makeActiveFight({
      id: 'f_worker_real_88',
      kind: 'experiment',
      limit_ms: 600000,
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        return jsonResponse(currentOptions);
      }
      if (url === '/api/owner/exports') {
        return jsonResponse({ connected: false, held_by: [], exports: [] });
      }
      if (url === '/api/fights' && init?.method === 'POST') {
        return jsonResponse(createdReal, 201);
      }
      if (url === '/api/fights/f_worker_real_88/start' && init?.method === 'POST') {
        currentOptions = {
          ...currentOptions,
          active_fight_id: 'f_worker_real_88',
          worker: {
            connected: false,
            last_seen_at: null,
            job: {
              job_id: 'j_88888888888888888888888888888888',
              fight_id: 'f_worker_real_88',
              state: 'queued',
              approved_at: '2026-12-30T22:55:00Z',
              expires_at: '2026-12-30T23:05:00Z',
              claimed_at: null,
            },
          },
        };
        return jsonResponse(createdReal, 202);
      }
      if (url === '/api/fights/f_worker_real_88') {
        return jsonResponse(createdReal);
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    render(<App initialPath="/owner" />);

    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));

    await user.click(await screen.findByRole('button', { name: 'Start real setup test' }));

    const confirmRegion = screen.getByRole('region', { name: 'Confirm real setup test' });
    expect(confirmRegion).toHaveTextContent(/approves one single run/i);
    expect(confirmRegion).toHaveTextContent(/expires after 10 minutes/i);
    expect(confirmRegion).toHaveTextContent(/ZimaOS must also be started for this fight/i);

    await user.click(screen.getByRole('button', { name: 'Confirm and start setup test' }));

    // Must stay on the owner page and show the fight ID + exact command in the worker status card.
    const workerSection = await screen.findByRole('region', { name: 'ZimaOS Worker' });
    await waitFor(() => {
      expect(
        within(workerSection).getByText('scripts/worker/start --real f_worker_real_88'),
      ).toBeInTheDocument();
    });
    expect(
      screen.getByRole('heading', { level: 1, name: "Promoter's Office" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Fight arena' })).not.toBeInTheDocument();
    expect(
      within(workerSection).getByRole('link', { name: 'f_worker_real_88' }),
    ).toHaveAttribute('href', '/fights/f_worker_real_88');
  });

  it('handles an expired approval (preparing back to pending with stage null) cleanly on both OwnerPage and FightPage', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let fightState: Fight = makeActiveFight({
      id: 'f_expired_1',
      status: 'pending',
      stage: 'preparing',
    });
    let currentOptions: OwnerOptions = {
      ...sampleOwnerOptions,
      active_fight_id: 'f_expired_1',
      worker: {
        connected: false,
        last_seen_at: null,
        job: {
          job_id: 'j_99999999999999999999999999999999',
          fight_id: 'f_expired_1',
          state: 'queued',
          approved_at: '2026-12-30T22:45:00Z',
          expires_at: '2026-12-30T22:55:00Z',
          claimed_at: null,
        },
      },
    };
    const nextFight = makeActiveFight({
      id: 'f_fresh_2',
      status: 'pending',
      stage: 'preparing',
    });
    let createdNewFight = false;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/owner/options') {
        return jsonResponse(currentOptions);
      }
      if (url === '/api/owner/exports') {
        return jsonResponse(sampleExports);
      }
      if (url === '/api/fights/f_expired_1') {
        return jsonResponse(fightState);
      }
      if (url.startsWith('/api/fights/f_expired_1/events')) {
        return jsonResponse({ events: [] });
      }
      if (url === '/api/fights' && init?.method === 'POST') {
        createdNewFight = true;
        return jsonResponse(nextFight, 201);
      }
      if (url === '/api/fights/f_fresh_2/start' && init?.method === 'POST') {
        return jsonResponse(nextFight, 202);
      }
      if (url === '/api/fights/f_fresh_2') {
        return jsonResponse(nextFight);
      }
      if (url.startsWith('/api/fights/f_fresh_2/events')) {
        return jsonResponse({ events: [] });
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const ownerRender = render(<App initialPath="/owner" />);

    await user.type(screen.getByLabelText('Owner token'), SECRET_TOKEN);
    await user.click(screen.getByRole('button', { name: 'Unlock office' }));

    expect(
      await screen.findByRole('button', { name: 'Create and start sample fight' }),
    ).toBeDisabled();

    // Approval expires: fight goes back to pending with stage null, job disappears.
    fightState = { ...fightState, status: 'pending', stage: null };
    currentOptions = {
      ...currentOptions,
      active_fight_id: null,
      worker: {
        connected: false,
        last_seen_at: null,
        job: null,
      },
    };

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5100);
    });

    expect(
      await screen.findByText(/Approval expired for fight f_expired_1 before the worker picked it up/i),
    ).toBeInTheDocument();
    // Creating a new fight is now re-enabled; navigate to FightPage with owner token active.
    const startBtn = screen.getByRole('button', { name: 'Create and start sample fight' });
    expect(startBtn).toBeEnabled();
    await user.click(startBtn);
    expect(createdNewFight).toBe(true);

    // Now on FightPage (/fights/f_fresh_2) with owner token in memory while preparing.
    expect(
      await screen.findByText('Restoring the fighters, the bell has not rung'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel fight' })).toBeInTheDocument();
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0]!;

    // Approval expires on the server (preparing -> pending with stage null).
    const expiredFreshFight: Fight = { ...nextFight, status: 'pending', stage: null };
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/fights/f_fresh_2') {
        return jsonResponse(expiredFreshFight);
      }
      if (url.startsWith('/api/fights/f_fresh_2/events')) {
        return jsonResponse({ events: [] });
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5100);
    });

    expect(
      await screen.findByText(
        'The 10-minute approval expired before the worker picked up this fight. Nothing ran.',
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText('Restoring the fighters, the bell has not rung'),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cancel fight' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: "Open Promoter's Office" })).toHaveAttribute(
      'href',
      '/owner',
    );
    expect(stream.closed).toBe(true);
    // Must not reopen EventSource in a loop after closing.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(MockEventSource.instances).toHaveLength(1);
    ownerRender.unmount();
  });
});
