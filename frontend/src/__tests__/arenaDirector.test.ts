import { describe, expect, it } from 'vitest';
import replayKnockoutJson from '../../../contracts/examples/replay-f_sample_knockout.json';
import replayNoContestJson from '../../../contracts/examples/replay-f_sample_no_contest.json';
import replayPointsJson from '../../../contracts/examples/replay-f_sample_points.json';
import {
  canReact,
  directArena,
  freshCorners,
  mascotsFor,
  poseForMove,
  reactionTo,
  type DirectorInput,
} from '../lib/arenaDirector';
import type { ScheduledEvent } from '../lib/replayTiming';
import type { CornerId, Decision, Fight, FightEvent, Replay } from '../types/api';

const pointsFight = (replayPointsJson as unknown as Replay).fight;
const knockoutFight = (replayKnockoutJson as unknown as Replay).fight;
const noContestFight = (replayNoContestJson as unknown as Replay).fight;

function withTools(fight: Fight, a: string, b: string): Fight {
  return {
    ...fight,
    corners: { a: { ...fight.corners.a, tool: a }, b: { ...fight.corners.b, tool: b } },
  };
}

const realPair = withTools(pointsFight, 'claude', 'codex');

function running(extra: Partial<Fight> = {}): Fight {
  return { ...realPair, status: 'running', stage: 'fighting', decision: null, ended_at: null, ...extra };
}

let nextId = 1;
function ev(corner: CornerId | null, rest: Record<string, unknown>): ScheduledEvent {
  const id = nextId;
  nextId += 1;
  const event = { id, fight_id: 'f', corner, t_ms: id * 1000, text: 'x', ...rest } as unknown as FightEvent;
  return { event, displayMs: id * 1000, estimated: false, phase: event.type === 'fight_start' ? 'start' : 'fight' };
}
const bell = () => ev(null, { type: 'fight_start', data: { limit_ms: 600000 } });
const read = (c: CornerId) => ev(c, { type: 'file_read', data: { action: 'read', path: 'a.py' } });
const search = (c: CornerId) => ev(c, { type: 'file_read', data: { action: 'search', path: null } });
const edit = (c: CornerId, files = 1, other = 0) =>
  ev(c, { type: 'file_edit', data: { paths: Array.from({ length: files }, (_, i) => `f${i}.py`), other_files: other } });
const tests = (c: CornerId, passed: number, failed: number) => ev(c, { type: 'test_run', data: { passed, failed } });
const message = (c: CornerId) => ev(c, { type: 'message', data: {} });
const command = (c: CornerId) => ev(c, { type: 'command', data: { programs: ['git'], exit_code: 0 } });
const finished = (c: CornerId) => ev(c, { type: 'finished', data: { time_ms: 1000, exit_code: 0 } });
const timeout = (c: CornerId) => ev(c, { type: 'timeout', data: { time_ms: 1000, exit_code: null } });
const grade = (c: CornerId) =>
  ev(c, {
    type: 'grade',
    data: { valid: true, visible: { passed: 1, total: 1 }, hidden: { passed: 1, total: 1 }, invalid_reasons: [] },
  });

function live(fight: Fight, events: ScheduledEvent[] = []) {
  return directArena({ fight, mode: 'live', events, decisionRevealed: false });
}
function replay(fight: Fight, events: ScheduledEvent[], decisionRevealed: boolean) {
  return directArena({ fight, mode: 'replay', events, decisionRevealed });
}

describe('mascots', () => {
  it('makes Claude Code Santa and Codex the reindeer, whichever corner they stand in', () => {
    expect(mascotsFor('claude', 'codex')).toEqual({ a: 'santa', b: 'reindeer' });
    expect(mascotsFor('codex', 'claude')).toEqual({ a: 'reindeer', b: 'santa' });
  });

  it('gives any other pair Santa in corner A and the reindeer in corner B', () => {
    expect(mascotsFor('sample-a', 'sample-b')).toEqual({ a: 'santa', b: 'reindeer' });
    expect(mascotsFor('claude', 'claude')).toEqual({ a: 'santa', b: 'reindeer' });
  });

  it('never gives both corners the same mascot when only one tool is known', () => {
    expect(mascotsFor('codex', 'other')).toEqual({ a: 'reindeer', b: 'santa' });
    expect(mascotsFor('other', 'claude')).toEqual({ a: 'reindeer', b: 'santa' });
  });
});

describe('each real event becomes one move', () => {
  const cases: [string, () => ScheduledEvent, string][] = [
    ['reading a file is thinking', () => read('a'), 'think'],
    ['searching is a raised guard', () => search('a'), 'guard'],
    ['editing one file is a punch', () => edit('a'), 'jab'],
    ['editing several files is a combination', () => edit('a', 3), 'combo'],
    ['files the fighter named itself count toward a combination', () => edit('a', 1, 1), 'combo'],
    ['a test run with failures is a stumble', () => tests('a', 2, 1), 'stumble'],
    ['a test run that all passed is a cheer', () => tests('a', 4, 0), 'cheer'],
    ['a test run that ran nothing is neutral', () => tests('a', 0, 0), 'idle'],
    ['a message is neutral', () => message('a'), 'idle'],
    ['a command is a raised guard', () => command('a'), 'guard'],
    ['finishing walks back to the corner', () => finished('a'), 'corner'],
    ['running out of time walks back to the corner', () => timeout('a'), 'corner'],
  ];
  it.each(cases)('%s', (_name, make, move) => {
    const event = make();
    const direction = live(running(), [bell(), event]);
    expect(direction.phase).toBe('fighting');
    expect(direction.fighters.a.move).toBe(move);
    expect(direction.fighters.a.eventId).toBe(event.event.id);
    // The other corner did nothing, so it only stands ready.
    expect(direction.fighters.b.move).toBe('idle');
    expect(direction.fighters.b.eventId).toBeNull();
  });

  it('shows what Codex really logged: commands, named only as far as the record proves', () => {
    const shell = (programs: string[], exit_code: number | null = 0) => {
      const { tag, move } = live(running(), [bell(), ev('b', { type: 'command', data: { programs, exit_code } })]).fighters.b;
      return [move, tag];
    };
    expect(shell(['rg'])).toEqual(['guard', 'SEARCH']);
    expect(shell(['rg'], 1)).toEqual(['guard', 'SEARCH']);
    expect(shell(['cat'])).toEqual(['guard', 'COMMAND: CAT']); // "cat" can also write a file.
    expect(shell(['python', 'other'])).toEqual(['guard', 'COMMAND: PYTHON +1']);
    expect(shell(['other'])).toEqual(['guard', 'COMMAND']);
    // A refused command has no exit code, so nothing says that the search happened.
    expect(shell(['rg'], null)).toEqual(['guard', 'COMMAND: RG']);
    expect(shell(['rg', 'cat'])).toEqual(['guard', 'COMMAND: RG +1']);
  });

  it('a failed test makes that fighter stumble, never the other one', () => {
    const direction = live(running(), [bell(), edit('a'), tests('b', 1, 3)]);
    expect(direction.fighters.b.move).toBe('stumble');
    expect(direction.fighters.a.move).toBe('jab');
  });

  it('shows only the newest event of each corner', () => {
    const direction = live(running(), [bell(), edit('a'), read('a'), tests('b', 0, 1), search('b')]);
    expect(direction.fighters.a.move).toBe('think');
    expect(direction.fighters.b.move).toBe('guard');
  });

  it('keeps a fighter that finished in its corner whatever arrives later', () => {
    const direction = live(running(), [bell(), finished('a'), edit('a'), edit('b')]);
    expect(direction.fighters.a.move).toBe('corner');
    expect(direction.fighters.b.move).toBe('jab');
  });

  it('gives the same picture for the same events, live or replayed', () => {
    const events = [bell(), edit('a', 2), tests('b', 0, 2)];
    const liveView = live(running(), events);
    const replayView = replay(realPair, events, false);
    expect(replayView.fighters).toEqual(liveView.fighters);
    expect(replayView.phase).toBe(liveView.phase);
    expect(live(running(), events)).toEqual(liveView);
  });
});

describe('stages of a live fight', () => {
  it('keeps both fighters out of the ring before a fight starts', () => {
    const direction = live(running({ status: 'pending', stage: null }));
    expect(direction.phase).toBe('not_started');
    expect(direction.fighters.a.move).toBe('offstage');
    expect(direction.callout).toBeNull();
  });

  it('walks the fighters in while preparing and waits for the bell without announcing a fight', () => {
    const direction = live(running({ status: 'running', stage: 'preparing' }));
    expect(direction.phase).toBe('preparing');
    expect(direction.fighters.a.move).toBe('entrance');
    expect(direction.fighters.b.move).toBe('entrance');
    expect(direction.plate).toBe('Waiting for bell');
    expect(direction.callout).toBeNull();
    expect(direction.referee).toBe('idle');
  });

  it('rings the bell and calls FIGHT! only for the real fight_start event', () => {
    const start = bell();
    const direction = live(running(), [start]);
    expect(direction.referee).toBe('bell');
    expect(direction.callout).toEqual({ text: 'FIGHT!', key: `bell-${start.event.id}`, lasting: false });
    // Once a fighter has done something, the bell is old news.
    const later = live(running(), [start, read('a')]);
    expect(later.callout).toBeNull();
    expect(later.referee).toBe('idle');
    // No bell event, no announcement.
    expect(live(running(), []).callout).toBeNull();
  });

  it('has Mrs. Claus read the list while grading, with no winner', () => {
    const direction = live(running({ status: 'grading', stage: 'grading' }), [bell(), edit('a')]);
    expect(direction.phase).toBe('grading');
    expect(direction.referee).toBe('list');
    expect(direction.fighters.a.move).toBe('corner');
    expect(direction.winner).toBeNull();
    expect(direction.callout).toBeNull();
  });

  it('shows no winner and no celebration while a fight waits for a ruling', () => {
    const waiting = running({
      status: 'grading',
      stage: null,
      corners: {
        a: {
          ...realPair.corners.a,
          reviews: [{ code: 'ungraded_change', evidence: 'notes.txt', ruling: null, note: null }],
        },
        b: realPair.corners.b,
      },
    });
    const direction = live(waiting, [bell(), edit('a')]);
    expect(direction.phase).toBe('review');
    expect(direction.plate).toBe('Waiting for a ruling');
    expect(direction.winner).toBeNull();
    expect(direction.callout).toBeNull();
    expect(direction.fighters.a.move).toBe('corner');
    expect(direction.fighters.b.move).toBe('corner');
  });

  it('sends both fighters to their corners when a cancel is being cleaned up', () => {
    const direction = live(running({ stage: 'stopping' }), [bell(), edit('a')]);
    expect(direction.phase).toBe('stopping');
    expect(direction.winner).toBeNull();
  });
});

describe('the end of a fight comes only from the recorded decision', () => {
  it('gives the belt to the corner the decision names', () => {
    const direction = replay(realPair, [], true);
    expect(realPair.decision?.winner).toBe('a');
    expect(direction.phase).toBe('winner');
    expect(direction.winner).toBe('a');
    expect(direction.fighters.a.move).toBe('victory');
    expect(direction.fighters.b.move).toBe('sad');
    expect(direction.referee).toBe('point_a');
    expect(direction.callout?.text).toBe('WINNER!');
  });

  it('follows the decision, not the corner or the mascot', () => {
    const decision: Decision = { ...(realPair.decision as Decision), winner: 'b' };
    const direction = replay({ ...realPair, decision }, [], true);
    expect(direction.winner).toBe('b');
    expect(direction.fighters.b.move).toBe('victory');
    expect(direction.fighters.b.mascot).toBe('reindeer');
    expect(direction.fighters.a.move).toBe('sad');
    expect(direction.referee).toBe('point_b');
  });

  it('keeps the winner hidden in a replay until the decision is revealed', () => {
    const events = [bell(), edit('a'), finished('a'), finished('b')];
    const direction = replay(realPair, events, false);
    expect(direction.winner).toBeNull();
    expect(direction.callout).toBeNull();
    expect(direction.fighters.a.move).not.toBe('victory');
    expect(direction.fighters.b.move).not.toBe('sad');
    expect(direction.description).not.toMatch(/winner|belt/i);
  });

  it('shows grading in a replay once grade events are visible, still without a winner', () => {
    const direction = replay(realPair, [bell(), finished('a'), finished('b'), grade('a')], false);
    expect(direction.phase).toBe('grading');
    expect(direction.referee).toBe('list');
    expect(direction.winner).toBeNull();
  });

  it('waits for the bell at the very start of a replay', () => {
    const direction = replay(realPair, [], false);
    expect(direction.phase).toBe('preparing');
    expect(direction.plate).toBe('Waiting for bell');
  });

  it('swaps presents for a draw', () => {
    const decision: Decision = { outcome: 'draw', winner: null, reason_code: 'within_three_points', reason: 'Close.' };
    const direction = replay({ ...realPair, decision }, [], true);
    expect(direction.phase).toBe('draw');
    expect(direction.winner).toBeNull();
    expect(direction.fighters.a.move).toBe('gift');
    expect(direction.fighters.b.move).toBe('gift');
    expect(direction.callout?.text).toBe('DRAW');
  });

  it('shows both fighters disappointed when there is no winner', () => {
    const decision: Decision = { outcome: 'no_winner', winner: null, reason_code: 'no_valid_fix', reason: 'None.' };
    const direction = replay({ ...realPair, decision }, [], true);
    expect(direction.phase).toBe('no_winner');
    expect(direction.winner).toBeNull();
    expect(direction.fighters.a.move).toBe('sad');
    expect(direction.fighters.b.move).toBe('sad');
  });

  it('waves off a no contest so that it never looks like a loss', () => {
    const direction = replay(withTools(noContestFight, 'claude', 'codex'), [], true);
    expect(direction.phase).toBe('no_contest');
    expect(direction.referee).toBe('wave_off');
    expect(direction.winner).toBeNull();
    expect(direction.fighters.a.move).toBe('corner');
    expect(direction.fighters.b.move).toBe('corner');
    expect(direction.callout?.text).toBe('NO CONTEST');
  });

  it('never names a winner for a setup test, even when its data holds one', () => {
    const experiment: Fight = { ...realPair, kind: 'experiment' };
    const direction = replay(experiment, [], true);
    expect(direction.phase).toBe('unscored');
    expect(direction.winner).toBeNull();
    expect(direction.fighters.a.move).toBe('corner');
    expect(direction.callout?.text).toBe('NOT SCORED');
    expect(direction.description).toMatch(/^Setup test/);
  });

  it('names no winner when a finished fight has no decision', () => {
    const direction = live({ ...knockoutFight, decision: null });
    expect(direction.phase).toBe('finished');
    expect(direction.winner).toBeNull();
    expect(direction.callout).toBeNull();
  });

  it('says in words what kind of fight it is and what each move stands for', () => {
    const direction = live(running(), [bell(), edit('a'), tests('b', 0, 2)]);
    expect(direction.description).toMatch(/^Sample data, live view\./);
    expect(live(running({ kind: 'official' }), []).description).toMatch(/^Official fight, live view\./);
    expect(direction.description).toContain("as Santa's Heavyweight, throws a punch: it edited a file.");
    expect(direction.description).toContain('as the Rebel Reindeer, stumbles: its own test run had 2 failed.');
    expect(replay(realPair, [], true).description).toMatch(/^Sample data, replay\./);
  });
});

describe('the tag at a fighter', () => {
  const tagOf = (event: ScheduledEvent, corner: CornerId = 'a') => live(running(), [bell(), event]).fighters[corner].tag;

  it('names the recorded event with facts from the event only', () => {
    expect(tagOf(edit('a'))).toBe('EDIT');
    expect(tagOf(edit('a', 2, 1))).toBe('EDIT: 3 FILES');
    expect(tagOf(tests('a', 3, 2))).toBe('2 TESTS FAILED');
    expect(tagOf(tests('a', 3, 1))).toBe('1 TEST FAILED');
    expect(tagOf(tests('a', 4, 0))).toBe('4 TESTS PASSED');
    expect(tagOf(read('a'))).toBe('READ');
    expect(tagOf(search('a'))).toBe('SEARCH');
    expect(tagOf(command('a'))).toBe('COMMAND: GIT');
    expect(tagOf(finished('a'))).toBe('FINISHED');
    expect(tagOf(timeout('a'))).toBe('TIME UP');
  });

  it('gives no tag to a fighter without a recorded move', () => {
    expect(tagOf(edit('a'), 'b')).toBeNull();
    expect(tagOf(message('a'))).toBeNull();
    const direction = live(running(), []);
    expect(direction.fighters.a.tag).toBeNull();
    expect(direction.fighters.b.tag).toBeNull();
  });

  it('says in the text alternative that the sparring means nothing', () => {
    expect(live(running(), [bell(), edit('a')]).description).toContain(
      'Between recorded events the fighters spar for show: that means nothing.',
    );
    expect(replay(realPair, [], true).description).not.toContain('spar for show');
  });
});

describe('playing a move', () => {
  it('plays a fresh move and then settles', () => {
    // A recorded edit is the big wind-up punch. The plain jab belongs to the sparring.
    expect(poseForMove('jab', 0)).toBe('heavy');
    expect(poseForMove('jab', 5000)).toBe('guard');
    expect(poseForMove('stumble', 100)).toBe('hit');
    expect(poseForMove('stumble', 60000)).toBe('idle');
    expect(poseForMove('cheer', 100)).toBe('cheer');
    expect(poseForMove('think', 100)).toBe('think');
    expect(poseForMove('think', 60000)).toBe('idle');
    expect(poseForMove('combo', 100)).toBe('heavy');
    expect(poseForMove('combo', 700)).toBe('jab');
    expect(poseForMove('combo', 1000)).toBe('heavy');
    expect(poseForMove('combo', 9000)).toBe('guard');
  });

  it('shows only the settled pose for old news, such as after a reload or a seek', () => {
    expect(poseForMove('jab', null)).toBe('guard');
    expect(poseForMove('combo', null)).toBe('guard');
    expect(poseForMove('stumble', null)).toBe('idle');
    expect(poseForMove('cheer', null)).toBe('idle');
    expect(poseForMove('gift', null)).toBe('giftGot');
    // The lasting states do not depend on age at all.
    expect(poseForMove('victory', null)).toBe('victory');
    expect(poseForMove('sad', null)).toBe('sad');
    expect(poseForMove('corner', null)).toBe('rest');
    expect(poseForMove('offstage', null)).toBe('offstage');
  });

  it('lets the other fighter block or dodge only while it is doing nothing important', () => {
    expect(reactionTo(2)).toBe('block');
    expect(reactionTo(3)).toBe('dodge');
    expect(canReact('idle', null)).toBe(true);
    expect(canReact('jab', null)).toBe(true);
    expect(canReact('stumble', 100)).toBe(false);
    expect(canReact('cheer', 100)).toBe(false);
    expect(canReact('corner', null)).toBe(false);
    expect(canReact('victory', null)).toBe(false);
  });
});

describe('fresh moves and jumps', () => {
  const memory = (a: number | null, b: number | null, count: number) => ({ latest: { a, b }, count });

  it('plays nothing on the first picture, so a reload in mid fight starts settled', () => {
    expect(freshCorners(null, memory(7, 9, 12))).toEqual({ a: false, b: false });
  });

  it('plays only the corner that got a new event', () => {
    expect(freshCorners(memory(7, 9, 12), memory(13, 9, 13))).toEqual({ a: true, b: false });
    expect(freshCorners(memory(null, null, 1), memory(null, 2, 2))).toEqual({ a: false, b: true });
  });

  it('plays nothing when nothing new arrived', () => {
    expect(freshCorners(memory(7, 9, 12), memory(7, 9, 12))).toEqual({ a: false, b: false });
  });

  it('treats a backlog, a seek forward and a seek back as jumps', () => {
    expect(freshCorners(memory(7, 9, 12), memory(40, 41, 41))).toEqual({ a: false, b: false });
    expect(freshCorners(memory(40, 41, 41), memory(7, 9, 12))).toEqual({ a: false, b: false });
    expect(freshCorners(memory(1, null, 2), memory(8, null, 9))).toEqual({ a: false, b: false });
  });

  it('still plays moves at 16x speed, where a few events arrive together', () => {
    expect(freshCorners(memory(7, 9, 12), memory(15, 16, 16))).toEqual({ a: true, b: true });
  });
});

// A type-level reminder that the director reads nothing but the fight and its visible events.
const _input: DirectorInput = { fight: pointsFight, mode: 'replay', events: [], decisionRevealed: false };
void _input;
