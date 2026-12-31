import { useCallback, useEffect, useRef, useState } from 'react';
import { Arena } from '../components/Arena';
import { DecisionPanel } from '../components/DecisionPanel';
import { ReviewPanel } from '../components/ReviewPanel';
import { audio } from '../lib/audio';
import type { ScheduledEvent } from '../lib/replayTiming';
import { Link } from '../router';
import type { Corner, CornerId, Decision, Fight, FightEvent, Grade } from '../types/api';

// Everything on this page is made up right here. It calls no API and can start nothing.

const PREVIEW_ID = 'preview-only';

const SAMPLE_PATCH = [
  'diff --git a/sleigh/route.py b/sleigh/route.py',
  '--- a/sleigh/route.py',
  '+++ b/sleigh/route.py',
  '@@ -1,3 +1,3 @@',
  ' def chimneys(houses):',
  '-    return houses - 1',
  '+    return houses',
].join('\n');

const GOOD: Grade = {
  valid: true,
  applied: true,
  visible: { passed: 4, total: 4 },
  hidden: { passed: 6, total: 6 },
  invalid_reasons: [],
};

const BAD: Grade = {
  valid: false,
  applied: true,
  visible: { passed: 4, total: 4 },
  hidden: { passed: 3, total: 6 },
  invalid_reasons: ['hidden_tests_failed'],
};

function corner(id: CornerId, extra: Partial<Corner> = {}): Corner {
  return {
    corner: id,
    tool: id === 'a' ? 'claude' : 'codex',
    tool_name: id === 'a' ? 'Claude Code' : 'Codex',
    version: 'preview',
    model: 'synthetic-preview',
    model_source: 'requested',
    time_ms: null,
    timed_out: null,
    exit_code: null,
    lines_added: null,
    lines_removed: null,
    lines_changed: null,
    patch: null,
    patch_status: 'none',
    fouls: [],
    reviews: [],
    grade: null,
    score: null,
    ...extra,
  };
}

function fight(extra: Partial<Fight> = {}): Fight {
  return {
    id: PREVIEW_ID,
    kind: 'sample',
    status: 'pending',
    stage: null,
    bug: {
      id: 'preview-bug',
      title: 'Synthetic preview: the sleigh skips one chimney',
      type: 'python',
      report:
        'This bug report is made up for the preview. No tool is running, and nothing on this page comes from a real fight.',
    },
    limit_ms: 600000,
    created_at: '2026-12-24T00:00:00Z',
    started_at: null,
    ended_at: null,
    scoring_version: 1,
    corners: { a: corner('a'), b: corner('b') },
    decision: null,
    no_contest_reason: null,
    no_contest_code: null,
    ...extra,
  };
}

const done = (id: CornerId, grade: Grade, extra: Partial<Corner> = {}): Corner =>
  corner(id, {
    time_ms: id === 'a' ? 41200 : 52800,
    timed_out: false,
    exit_code: 0,
    lines_added: 1,
    lines_removed: 1,
    lines_changed: 1,
    patch: SAMPLE_PATCH,
    patch_status: 'published',
    grade,
    ...extra,
  });

function ended(decision: Decision, a: Corner, b: Corner, extra: Partial<Fight> = {}): Fight {
  return fight({
    status: 'finished',
    started_at: '2026-12-24T00:00:05Z',
    ended_at: '2026-12-24T00:01:20Z',
    corners: { a, b },
    decision,
    ...extra,
  });
}

const MID_REPLAY: Fight = ended(
  { outcome: 'win', winner: 'a', reason_code: 'only_valid_fix', reason: 'Only A had a valid fix.' },
  done('a', GOOD),
  done('b', BAD),
);

type SceneId =
  | 'empty'
  | 'entrance'
  | 'bell'
  | 'working'
  | 'grading'
  | 'review'
  | 'win_a'
  | 'win_b'
  | 'draw'
  | 'no_winner'
  | 'no_contest'
  | 'setup';

const SCENES: Record<SceneId, { fight: Fight; mode: 'live' | 'replay'; revealed: boolean }> = {
  empty: { fight: fight(), mode: 'live', revealed: false },
  entrance: { fight: fight({ stage: 'preparing' }), mode: 'live', revealed: false },
  // The fighting states are shown the way a replay shows them before its decision is
  // revealed, so this made-up fight never carries a LIVE badge.
  bell: { fight: MID_REPLAY, mode: 'replay', revealed: false },
  working: { fight: MID_REPLAY, mode: 'replay', revealed: false },
  grading: {
    fight: fight({
      status: 'grading',
      stage: 'grading',
      started_at: '2026-12-24T00:00:05Z',
      corners: { a: done('a', GOOD), b: corner('b', { time_ms: 52800, timed_out: false, exit_code: 0 }) },
    }),
    mode: 'live',
    revealed: false,
  },
  review: {
    fight: fight({
      status: 'grading',
      stage: null,
      started_at: '2026-12-24T00:00:05Z',
      corners: {
        a: done('a', GOOD, {
          reviews: [{ code: 'ungraded_change', evidence: 'notes/wishlist.txt', ruling: null, note: null }],
        }),
        b: done('b', BAD, {
          reviews: [{ code: 'ungraded_change', evidence: 'notes/scratch.txt', ruling: null, note: null }],
        }),
      },
    }),
    mode: 'live',
    revealed: false,
  },
  win_a: {
    fight: ended(
      { outcome: 'win', winner: 'a', reason_code: 'only_valid_fix', reason: 'Only A had a valid fix.' },
      done('a', GOOD, {
        reviews: [{ code: 'ungraded_change', evidence: 'notes/wishlist.txt', ruling: 'allowed', note: 'A note file only.' }],
      }),
      done('b', BAD, {
        reviews: [{ code: 'ungraded_change', evidence: 'notes/scratch.txt', ruling: null, note: null }],
      }),
    ),
    mode: 'replay',
    revealed: true,
  },
  win_b: {
    fight: ended(
      { outcome: 'win', winner: 'b', reason_code: 'higher_score', reason: 'B scored 8.0 points more than A.' },
      done('a', GOOD, { score: { speed: 40, size: 42, total: 82 } }),
      done('b', GOOD, { score: { speed: 45, size: 45, total: 90 } }),
    ),
    mode: 'replay',
    revealed: true,
  },
  draw: {
    fight: ended(
      { outcome: 'draw', winner: null, reason_code: 'within_three_points', reason: 'The scores were within 3 points.' },
      done('a', GOOD, { score: { speed: 44, size: 44, total: 88 } }),
      done('b', GOOD, { score: { speed: 45, size: 45, total: 90 } }),
    ),
    mode: 'replay',
    revealed: true,
  },
  no_winner: {
    fight: ended(
      { outcome: 'no_winner', winner: null, reason_code: 'no_valid_fix', reason: 'Neither fix was valid.' },
      done('a', BAD),
      done('b', BAD),
    ),
    mode: 'replay',
    revealed: true,
  },
  no_contest: {
    fight: fight({
      status: 'no_contest',
      started_at: '2026-12-24T00:00:05Z',
      ended_at: '2026-12-24T00:00:40Z',
      no_contest_code: 'cancelled',
      no_contest_reason: 'Synthetic preview: the owner stopped this made-up fight.',
    }),
    mode: 'replay',
    revealed: true,
  },
  setup: {
    fight: ended(
      { outcome: 'unscored', winner: null, reason_code: 'experiment', reason: 'This experiment was unscored.' },
      done('a', GOOD),
      done('b', GOOD),
      { kind: 'experiment' },
    ),
    mode: 'replay',
    revealed: true,
  },
};

type Step =
  | { scene: SceneId }
  | { add: 'read' | 'search' | 'edit' | 'combo' | 'pass' | 'fail' | 'finish'; corner: CornerId };

const BUTTONS: { label: string; steps: Step[] }[] = [
  { label: 'Fighter entrance', steps: [{ scene: 'empty' }, { scene: 'entrance' }] },
  { label: 'Waiting for bell', steps: [{ scene: 'entrance' }] },
  { label: 'Bell and FIGHT!', steps: [{ scene: 'bell' }] },
  { label: 'Thinking', steps: [{ add: 'read', corner: 'a' }, { add: 'search', corner: 'b' }] },
  { label: 'Punch (Claude Code edits)', steps: [{ add: 'edit', corner: 'a' }] },
  { label: 'Punch (Codex edits)', steps: [{ add: 'edit', corner: 'b' }] },
  { label: 'Combination (edits 3 files)', steps: [{ add: 'combo', corner: 'a' }] },
  { label: 'Test pass', steps: [{ add: 'pass', corner: 'a' }] },
  { label: 'Test failure', steps: [{ add: 'fail', corner: 'b' }] },
  { label: 'Fighter finishes', steps: [{ add: 'finish', corner: 'a' }] },
  { label: 'Grading', steps: [{ scene: 'grading' }] },
  { label: 'Manual review', steps: [{ scene: 'review' }] },
  { label: 'Claude victory', steps: [{ scene: 'win_a' }] },
  { label: 'Codex victory', steps: [{ scene: 'win_b' }] },
  { label: 'Draw', steps: [{ scene: 'draw' }] },
  { label: 'No winner', steps: [{ scene: 'no_winner' }] },
  { label: 'No contest', steps: [{ scene: 'no_contest' }] },
  { label: 'Setup test, not scored', steps: [{ scene: 'setup' }] },
];

/** The whole show: which button to press, and how long to watch it. */
const SHOW: [number, number][] = [
  [0, 3000], [2, 1900], [3, 1800], [4, 1000], [5, 1000], [6, 1900], [8, 2300], [7, 2300],
  [5, 1000], [9, 2200], [10, 2600], [11, 2600], [12, 4200], [13, 3600], [14, 3600], [16, 3000],
];

function makeEvent(id: number, step: Extract<Step, { add: string }>): FightEvent {
  const base = { id, fight_id: PREVIEW_ID, corner: step.corner, t_ms: id * 3000 };
  switch (step.add) {
    case 'read':
      return { ...base, type: 'file_read', text: 'Read a file', data: { action: 'read', path: 'sleigh/route.py' } };
    case 'search':
      return { ...base, type: 'file_read', text: 'Searched the code', data: { action: 'search', path: null } };
    case 'edit':
      return { ...base, type: 'file_edit', text: 'Edited a file', data: { paths: ['sleigh/route.py'], other_files: 0 } };
    case 'combo':
      return {
        ...base,
        type: 'file_edit',
        text: 'Edited 3 files',
        data: { paths: ['sleigh/route.py', 'sleigh/reins.py', 'sleigh/bells.py'], other_files: 0 },
      };
    case 'pass':
      return { ...base, type: 'test_run', text: 'Ran the tests', data: { passed: 4, failed: 0 } };
    case 'fail':
      return { ...base, type: 'test_run', text: 'Ran the tests', data: { passed: 2, failed: 2 } };
    case 'finish':
      return { ...base, type: 'finished', text: 'Finished', data: { time_ms: id * 3000, exit_code: 0 } };
  }
}

const BELL: FightEvent = {
  id: 1,
  fight_id: PREVIEW_ID,
  corner: null,
  t_ms: 0,
  type: 'fight_start',
  text: 'The bell rang (synthetic preview)',
  data: { limit_ms: 600000 },
};

export function PreviewPage() {
  const [scene, setScene] = useState<SceneId>('entrance');
  const [events, setEvents] = useState<FightEvent[]>([]);
  const [current, setCurrent] = useState(1);
  const [showing, setShowing] = useState(false);
  const nextId = useRef(2);
  const timers = useRef<number[]>([]);

  const clearTimers = useCallback(() => {
    for (const timer of timers.current) {
      window.clearTimeout(timer);
    }
    timers.current = [];
  }, []);

  useEffect(() => clearTimers, [clearTimers]);

  useEffect(() => audio.begin(), []);

  const showRing = useCallback(() => {
    const ring = document.querySelector('.preview-page .ring-stage');
    if (ring && typeof ring.scrollIntoView === 'function') {
      ring.scrollIntoView({ block: 'nearest' });
    }
  }, []);

  const press = useCallback((index: number) => {
    const button = BUTTONS[index];
    if (!button) {
      return;
    }
    setCurrent(index);
    button.steps.forEach((step, order) => {
      const run = () => {
        if ('scene' in step) {
          setScene(step.scene);
          setEvents(step.scene === 'bell' ? [BELL] : []);
          nextId.current = 2;
        } else {
          const id = nextId.current;
          nextId.current += 1;
          setScene('working');
          setEvents((prev) => [...(prev.length === 0 ? [BELL] : prev), makeEvent(id, step)]);
        }
      };
      if (order === 0) {
        run();
      } else {
        timers.current.push(window.setTimeout(run, 120 * order));
      }
    });
  }, []);

  const stopShow = useCallback(() => {
    clearTimers();
    setShowing(false);
  }, [clearTimers]);

  const playShow = useCallback(() => {
    clearTimers();
    setShowing(true);
    showRing();
    let at = 0;
    for (const [index, hold] of SHOW) {
      timers.current.push(window.setTimeout(() => press(index), at));
      at += hold;
    }
    timers.current.push(window.setTimeout(() => setShowing(false), at));
  }, [clearTimers, press, showRing]);

  const view = SCENES[scene];
  const visible: ScheduledEvent[] = events.map((event) => ({
    event,
    displayMs: event.t_ms ?? 0,
    estimated: false,
    phase: event.type === 'fight_start' ? 'start' : 'fight',
  }));
  const clock = scene === 'working' || scene === 'bell' ? (events.length - 1) * 3000 : null;
  const clocks = { a: clock, b: clock };

  return (
    <div className="preview-page">
      <div className="preview-banner" role="note">
        <strong>SYNTHETIC PREVIEW: not a real fight</strong>
        <span>
          Every name, event, count and result below is made up on this page to show the ring. It
          calls no API, starts nothing and is never recorded.
        </span>
      </div>

      <header className="page-header">
        <p className="hero-kicker">Dress rehearsal</p>
        <h1 className="poster-title">Arena preview</h1>
        <p className="page-intro">
          Press a state to see how the ring shows it. <Link to="/owner">Back to the owner office</Link>
        </p>
        <p className="page-intro">
          Each state plays the same sound that a real event would, and still nothing real is
          started. Music, sound effects and volume are in the header.
        </p>
      </header>

      <div className="preview-controls" role="group" aria-label="Preview states">
        <button type="button" className="btn btn--gold" onClick={showing ? stopShow : playShow}>
          {showing ? 'Stop the show' : 'Play the whole show'}
        </button>
        {BUTTONS.map((button, index) => (
          <button
            key={button.label}
            type="button"
            className={`btn btn--small${current === index ? ' btn--primary' : ' btn--secondary'}`}
            aria-pressed={current === index}
            onClick={() => {
              stopShow();
              press(index);
              showRing();
            }}
          >
            {button.label}
          </button>
        ))}
      </div>

      <div className="fight-page">
        <Arena
          fight={view.fight}
          mode={view.mode}
          visibleEvents={visible}
          fightClockMs={clock}
          cornerClockMs={clocks}
          cornerTimeNotice={{ a: null, b: null }}
          decisionRevealed={view.revealed}
        />
        {scene === 'review' ? (
          <ReviewPanel
            fight={view.fight}
            token={null}
            onUpdated={() => undefined}
            onUnauthorized={() => undefined}
          />
        ) : (
          <DecisionPanel fight={view.fight} mode={view.mode} decisionRevealed={view.revealed} />
        )}
      </div>

      <div className="preview-banner" role="note">
        <strong>SYNTHETIC PREVIEW: not a real fight</strong>
      </div>
    </div>
  );
}
