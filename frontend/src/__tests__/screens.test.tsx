import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import fightsJson from '../../../contracts/examples/fights.json';
import replayPointsJson from '../../../contracts/examples/replay-f_sample_points.json';
import scoreboardJson from '../../../contracts/examples/scoreboard.json';
import { App } from '../App';
import { ESTIMATED_TIME_NOTICE } from '../lib/replayTiming';
import type { Fight, FightEvent, FightList, Replay, Scoreboard } from '../types/api';

const sampleFights = fightsJson as unknown as FightList;
const sampleReplayPoints = replayPointsJson as unknown as Replay;
const sampleScoreboard = scoreboardJson as unknown as Scoreboard;

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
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

describe('Thunderdome screens, honesty rules, and states', () => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;

  beforeEach(() => {
    MockEventSource.instances = [];
    vi.stubGlobal('EventSource', MockEventSource);
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    globalThis.EventSource = originalEventSource;
    vi.restoreAllMocks();
  });

  it('shows loading, error, and recovers on Retry without falling back to sample data', async () => {
    let callCount = 0;
    const fetchMock = vi.fn(async () => {
      callCount += 1;
      if (callCount === 1) {
        throw new TypeError('Failed to fetch');
      }
      return jsonResponse(sampleFights);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/" />);

    expect(screen.getByRole('status')).toHaveTextContent(/loading/i);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/could not reach the thunderdome api/i);
    // Must not silently show sample fight titles when API fails.
    expect(screen.queryByText('Splitting a bill loses money')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Splitting a bill loses money' }),
    ).toBeInTheDocument();
    expect(screen.getByText('SAMPLE DATA, not a real fight')).toBeInTheDocument();
  });

  it('does not show a made-up length when a replay has no recorded times', async () => {
    const { fight } = sampleReplayPoints;
    const replay: Replay = {
      ...sampleReplayPoints,
      fight: {
        ...fight,
        corners: { a: { ...fight.corners.a, time_ms: null }, b: { ...fight.corners.b, time_ms: null } },
      },
      events: sampleReplayPoints.events.map((event) => ({ ...event, t_ms: null })),
    };
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) =>
      String(input).endsWith('/replay') ? jsonResponse(replay) : jsonResponse(replay.fight)));

    render(<App initialPath="/fights/f_sample_points" />);

    expect(await screen.findByText('Fight length not recorded')).toBeInTheDocument();
    expect(screen.getByText('Order playback (exact times not recorded)')).toBeInTheDocument();
    expect(screen.queryByText(/^Playback (position|length)/)).not.toBeInTheDocument();
  });

  it('plays back a replay, hides winner before decision, shows null-time notice only on Corner B, and reveals on Skip to the decision', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/fights/f_sample_points') {
        return jsonResponse(sampleReplayPoints.fight);
      }
      if (url === '/api/fights/f_sample_points/replay') {
        return jsonResponse(sampleReplayPoints);
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/fights/f_sample_points" />);

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Splitting a bill loses money' }),
    ).toBeInTheDocument();

    // Honesty labels: sample banner, REPLAY badge, never LIVE.
    expect(screen.getByText('SAMPLE DATA, not a real fight')).toBeInTheDocument();
    expect(screen.getByText('REPLAY')).toBeInTheDocument();
    expect(screen.queryByText('LIVE')).not.toBeInTheDocument();

    // Corner B has null step times -> exact required words once. Corner A has exact times -> not shown there.
    expect(screen.getAllByText(ESTIMATED_TIME_NOTICE)).toHaveLength(1);
    // The clock of the playback is not called the length of the fight.
    expect(screen.getByText(/^Playback position \d/)).toBeInTheDocument();
    expect(screen.getByText(/^Playback length \d/)).toBeInTheDocument();

    // Winner hidden before decision moment.
    expect(screen.queryByText('WINNER')).not.toBeInTheDocument();
    expect(screen.queryByText('90.0 / 100.0')).not.toBeInTheDocument();

    // The bell rings when Play is pressed, not silently while the page waits for the viewer.
    expect(document.querySelector('.ring-callout')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Play' }));
    expect(document.querySelector('.ring-callout')).toHaveAttribute('data-label', 'FIGHT!');
    await userEvent.click(screen.getByRole('button', { name: 'Restart' }));
    expect(document.querySelector('.ring-callout')).toBeNull();

    // Speed buttons exist: 1x, 4x, 16x.
    await userEvent.click(screen.getByRole('button', { name: '16x' }));
    expect(screen.getByRole('button', { name: '16x' })).toHaveAttribute('aria-pressed', 'true');

    // Skip to the decision reveals winner, points, and patches.
    const skipButtons = screen.getAllByRole('button', { name: 'Skip to the decision' });
    await userEvent.click(skipButtons[0]!);

    expect(
      await screen.findByRole('heading', { name: 'Corner A (Sample Tool A) wins on points' }),
    ).toBeInTheDocument();
    expect(screen.getByText('WINNER')).toBeInTheDocument();
    expect(screen.getByText('90.0 / 100.0')).toBeInTheDocument();
  });

  it('uses LIVE only for running fights, streams events via EventSource, and does not show LIVE for pending or grading', async () => {
    const runningFight: Fight = {
      ...sampleReplayPoints.fight,
      id: 'f_live_1',
      kind: 'official',
      status: 'running',
      stage: 'fighting',
      ended_at: null,
      decision: null,
      corners: {
        a: {
          ...sampleReplayPoints.fight.corners.a,
          tool: 'tool-a',
          tool_name: 'Tool A',
          model: 'model-a',
          model_source: 'confirmed',
          time_ms: null,
          patch: null,
          patch_status: 'none',
          grade: null,
          score: null,
        },
        b: {
          ...sampleReplayPoints.fight.corners.b,
          tool: 'tool-b',
          tool_name: 'Tool B',
          model: 'model-b',
          model_source: 'requested',
          time_ms: null,
          patch: null,
          patch_status: 'none',
          grade: null,
          score: null,
        },
      },
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/fights/f_live_1') {
        return jsonResponse(runningFight);
      }
      if (url.startsWith('/api/fights/f_live_1/events?after=0')) {
        return jsonResponse({ events: [] });
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/fights/f_live_1" />);

    expect(await screen.findByText('Official fight')).toBeInTheDocument();
    expect(screen.getByText('LIVE')).toBeInTheDocument();
    expect(screen.getByText('Confirmed by provider')).toBeInTheDocument();
    expect(screen.getByText('Requested only')).toBeInTheDocument();

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });

    const stream = MockEventSource.instances[0]!;
    const liveEvent: FightEvent = {
      id: 1,
      fight_id: 'f_live_1',
      corner: 'a',
      t_ms: 5000,
      type: 'message',
      text: 'Checking the failing unit test now.',
      data: {},
    };

    act(() => {
      stream.emitOpen();
      stream.emit('fight_event', liveEvent);
    });

    expect(await screen.findByText('Checking the failing unit test now.')).toBeInTheDocument();
    expect(screen.getByText('Stream connected')).toBeInTheDocument();

    // When the fight ends, a live viewer sees the decision, not a sealed replay.
    const finished: Fight = { ...sampleReplayPoints.fight, id: 'f_live_1', kind: 'official' };
    fetchMock.mockImplementation(async (input: RequestInfo | URL) =>
      jsonResponse(String(input).endsWith('/replay') ? { ...sampleReplayPoints, fight: finished } : finished),
    );
    act(() => {
      stream.emit('end', {});
    });
    expect(await screen.findByText('Both fixes work. A scored 90.0 and B scored 80.0.', { selector: '.decision-banner__reason' })).toBeInTheDocument();
    expect(screen.queryByText('LIVE')).not.toBeInTheDocument();
  });

  it('never shows sample records under the official banner and shows ErrorState with Retry on wrong-kind response', async () => {
    let calls = 0;
    const emptyOfficial: Scoreboard = {
      kind: 'official',
      scoring_version: 1,
      min_fights: 3,
      total_fights: 0,
      no_contests: 0,
      tools: [],
    };
    const fetchMock = vi.fn(async () => {
      calls += 1;
      return jsonResponse(calls === 1 ? sampleScoreboard : emptyOfficial);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/scoreboard" />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/could not load scoreboard/i);
    expect(alert).toHaveTextContent(/returned sample scoreboard data instead of official/i);
    expect(screen.queryByText('Sample Tool A')).not.toBeInTheDocument();
    expect(screen.queryByText(/calculating fight records/i)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('No official fights scored yet')).toBeInTheDocument();
  });

  it('renders Scoreboard empty official state, switches to sample with Not enough fights and no %, and shows fights beside % when enough is true', async () => {
    const emptyOfficial: Scoreboard = {
      kind: 'official',
      scoring_version: 1,
      min_fights: 3,
      total_fights: 0,
      no_contests: 0,
      tools: [],
    };
    const populatedOfficial: Scoreboard = {
      kind: 'official',
      scoring_version: 1,
      min_fights: 3,
      total_fights: 4,
      no_contests: 1,
      tools: [
        {
          tool: 'tool-a',
          tool_name: 'Tool A',
          overall: {
            fights: 4,
            wins: 3,
            losses: 1,
            draws: 0,
            valid_fixes: 4,
            enough: true,
            win_rate: 0.75,
            valid_fix_rate: 1.0,
            median_valid_time_ms: 90000,
          },
          by_type: {
            python: {
              fights: 2,
              wins: 2,
              losses: 0,
              draws: 0,
              valid_fixes: 2,
              enough: false,
              win_rate: null,
              valid_fix_rate: null,
              median_valid_time_ms: 85000,
            },
          },
          versions: [
            {
              version: '1.2.0',
              model: 'alpha-1',
              record: {
                fights: 4,
                wins: 3,
                losses: 1,
                draws: 0,
                valid_fixes: 4,
                enough: true,
                win_rate: 0.75,
                valid_fix_rate: 1.0,
                median_valid_time_ms: 90000,
              },
            },
          ],
        },
      ],
    };

    let officialCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/scoreboard?kind=official') {
        officialCalls += 1;
        return jsonResponse(officialCalls === 1 ? emptyOfficial : populatedOfficial);
      }
      if (url === '/api/scoreboard?kind=sample') {
        return jsonResponse(sampleScoreboard);
      }
      return jsonResponse({ error: { code: 'not_found', message: 'Not found' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/scoreboard" />);

    expect(await screen.findByText('No official fights scored yet')).toBeInTheDocument();
    expect(screen.getAllByText(/best on these fights/i).length).toBeGreaterThan(0);
    expect(screen.queryByText(/best ai/i)).not.toBeInTheDocument();

    // Switch to sample scoreboard where enough === false everywhere -> Not enough fights and zero "%"
    await userEvent.click(screen.getByRole('button', { name: 'View sample scoreboard' }));

    expect(await screen.findByText('SAMPLE DATA, not a real fight')).toBeInTheDocument();
    expect(screen.getAllByText('Not enough fights').length).toBeGreaterThan(0);
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();

    // Switch back to official (now populated with enough=true overall, enough=false python)
    await userEvent.click(screen.getByRole('button', { name: 'Official fights' }));

    expect(await screen.findByText('Tool A')).toBeInTheDocument();
    expect(screen.getAllByText('75.0%').length).toBeGreaterThan(0);
    expect(screen.getAllByText('(4 fights)').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Not enough fights').length).toBeGreaterThan(0);
  });

  it('filters Replays by kind and displays kind badges, results, and no-contest reasons', async () => {
    const experimentFight: Fight = {
      ...sampleReplayPoints.fight,
      id: 'f_exp_1',
      kind: 'experiment',
      decision: {
        outcome: 'unscored',
        winner: null,
        reason_code: 'experiment',
        reason: 'Setup check.',
      },
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('kind=experiment')) {
        return jsonResponse({ fights: [experimentFight] });
      }
      return jsonResponse({ fights: [...sampleFights.fights, experimentFight] });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/replays" />);

    expect(await screen.findByText('Sample Tool A reached its usage limit')).toBeInTheDocument();
    expect(screen.getByText(/A tool reached its plan usage limit\./)).toBeInTheDocument();
    expect(screen.getAllByText('SAMPLE DATA').length).toBeGreaterThan(0);
    expect(screen.getByText('SETUP TEST, NOT SCORED')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Setup tests' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('/api/fights?kind=experiment'),
        expect.any(Object),
      );
    });
    expect(screen.queryByText('Sample Tool A reached its usage limit')).not.toBeInTheDocument();
    expect(screen.getByText('SETUP TEST, NOT SCORED')).toBeInTheDocument();
  });

  it('cancels in-flight requests on navigation', async () => {
    let capturedSignal: AbortSignal | undefined;
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
      if (!capturedSignal) {
        capturedSignal = init?.signal ?? undefined;
        return new Promise<Response>(() => {
          // Intentionally unresolved to test abort on navigation.
        });
      }
      return Promise.resolve(
        jsonResponse({
          kind: 'official',
          scoring_version: 1,
          min_fights: 3,
          total_fights: 0,
          no_contests: 0,
          tools: [],
        }),
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App initialPath="/" />);

    await waitFor(() => {
      expect(capturedSignal).toBeDefined();
    });
    expect(capturedSignal?.aborted).toBe(false);

    await userEvent.click(screen.getByRole('link', { name: 'Scoreboard' }));

    expect(capturedSignal?.aborted).toBe(true);
    expect(await screen.findByText('No official fights scored yet')).toBeInTheDocument();
  });

  it('does not show LIVE for pending or grading fights and shows Not Found for 404 fight', async () => {
    const gradingFight: Fight = {
      ...sampleReplayPoints.fight,
      id: 'f_grading_1',
      kind: 'official',
      status: 'grading',
      stage: 'grading',
      ended_at: null,
      decision: null,
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/fights/f_grading_1') {
        return jsonResponse(gradingFight);
      }
      if (url.startsWith('/api/fights/f_grading_1/events')) {
        return jsonResponse({ events: [] });
      }
      return jsonResponse({ error: { code: 'not_found', message: 'No fight with that ID' } }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    const { unmount } = render(<App initialPath="/fights/f_grading_1" />);
    expect(await screen.findByText('GRADING')).toBeInTheDocument();
    expect(screen.queryByText('LIVE')).not.toBeInTheDocument();
    unmount();

    render(<App initialPath="/fights/f_missing" />);
    expect(await screen.findByRole('heading', { name: 'Fight not found' })).toBeInTheDocument();
    expect(screen.getByText('No fight with that ID')).toBeInTheDocument();
  });
});
