// Turns the real state of a fight into what the three characters in the ring are doing.
// It is pure: the same fight and the same events always give the same picture, whether the
// events arrived live, were replayed, or the page was reloaded in the middle of a fight.
//
// The moves are decoration. A big punch means "this tool edited a file". It never means damage,
// an advantage or a score. Only the referee's tests score a fight.
//
// Between recorded events the stage also lets the fighters spar for show. That layer lives in
// choreography.ts, reads no event, and never uses a pose or a tag that is decided here.
import type { ScheduledEvent } from './replayTiming';
import type { CornerId, Fight, FightEvent } from '../types/api';
import { isWaitingForReview } from './format';

export type Mascot = 'santa' | 'reindeer';

/** What a fighter is doing. Each one comes from a real event, or from the stage of the fight. */
export type FighterMove =
  | 'offstage'
  | 'entrance'
  | 'idle'
  | 'think'
  | 'guard'
  | 'jab'
  | 'combo'
  | 'stumble'
  | 'cheer'
  | 'corner'
  | 'victory'
  | 'gift'
  | 'sad';

export type RefereeMove =
  | 'idle'
  | 'bell'
  | 'list'
  | 'point_a'
  | 'point_b'
  | 'both'
  | 'shrug'
  | 'wave_off';

export type ArenaPhase =
  | 'not_started'
  | 'preparing'
  | 'fighting'
  | 'grading'
  | 'review'
  | 'stopping'
  | 'winner'
  | 'draw'
  | 'no_winner'
  | 'unscored'
  | 'no_contest'
  | 'finished';

export interface FighterBeat {
  mascot: Mascot;
  move: FighterMove;
  /** The event that caused the move, or null when the stage of the fight did. */
  eventId: number | null;
  /** One short line that says which real event the move stands for. */
  why: string;
  /**
   * A few words to show at the fighter while the move plays, such as EDIT or 2 TESTS FAILED.
   * Only moves that come from a recorded event have one, and it holds only facts of that event.
   */
  tag: string | null;
}

export interface ArenaDirection {
  phase: ArenaPhase;
  fighters: Record<CornerId, FighterBeat>;
  referee: RefereeMove;
  /** The big arcade announcement, and a key that changes when it should play again. */
  callout: { text: string; key: string; lasting: boolean } | null;
  /** The small plate under the ring, such as WAITING FOR BELL. */
  plate: string;
  /** Who gets the belt. Only ever set from the fight's decision. */
  winner: CornerId | null;
  /** A text alternative for the whole scene. */
  description: string;
}

export interface DirectorInput {
  fight: Fight;
  mode: 'live' | 'replay';
  /** The events that are visible now, oldest first. */
  events: readonly ScheduledEvent[];
  /** In a replay, whether the clock has reached the decision. Always false for a live fight. */
  decisionRevealed: boolean;
}

export const MASCOT_NAME: Record<Mascot, string> = {
  santa: "Santa's Heavyweight",
  reindeer: 'the Rebel Reindeer',
};

/** Claude Code is Santa and Codex is the reindeer. Any other pair: A is Santa, B the reindeer. */
export function mascotsFor(toolA: string, toolB: string): Record<CornerId, Mascot> {
  const byTool = (tool: string): Mascot | null =>
    tool === 'claude' ? 'santa' : tool === 'codex' ? 'reindeer' : null;
  const a = byTool(toolA);
  const b = byTool(toolB);
  if (a !== null && b !== null && a !== b) {
    return { a, b };
  }
  if (a !== null && b === null) {
    return { a, b: a === 'santa' ? 'reindeer' : 'santa' };
  }
  if (b !== null && a === null) {
    return { a: b === 'santa' ? 'reindeer' : 'santa', b };
  }
  return { a: 'santa', b: 'reindeer' };
}

function isTerminal(event: FightEvent): boolean {
  return event.type === 'finished' || event.type === 'timeout' || event.type === 'crash';
}

/** Programs that only ever look things up. */
const SEARCH_PROGRAMS: readonly string[] = ['rg', 'grep'];

/**
 * Some tools do all their work through shell commands, so a command is activity like any other.
 * Only the names of its programs are known. They prove a search, but not a read or an edit
 * ("cat" can also write a file), so everything else is shown as the command that it was.
 */
function moveForCommand(
  programs: readonly string[],
  exitCode: number | null,
): { move: FighterMove; why: string; tag: string } {
  const searched = exitCode === 0 || exitCode === 1; // 1 means that nothing was found.
  if (searched && programs.length > 0 && programs.every((name) => SEARCH_PROGRAMS.includes(name))) {
    return { move: 'guard', why: 'it searched the code', tag: 'SEARCH' };
  }
  const known = programs.filter((name) => name !== 'other');
  const more = programs.length - 1;
  return {
    move: 'guard',
    why: known.length > 0 ? `its log has the command ${known.join(', ')}` : 'its log has a command',
    tag: known[0] ? `COMMAND: ${known[0].toUpperCase()}${more > 0 ? ` +${more}` : ''}` : 'COMMAND',
  };
}

/** The move for one event of a corner, or null when the event says nothing about the ring. */
function moveForEvent(event: FightEvent): { move: FighterMove; why: string; tag: string | null } | null {
  switch (event.type) {
    case 'file_read':
      return event.data.action === 'search'
        ? { move: 'guard', why: 'it searched the code', tag: 'SEARCH' }
        : { move: 'think', why: 'it read a file', tag: 'READ' };
    case 'file_edit': {
      const files = event.data.paths.length + event.data.other_files;
      return files > 1
        ? { move: 'combo', why: `it edited ${files} files`, tag: `EDIT: ${files} FILES` }
        : { move: 'jab', why: 'it edited a file', tag: 'EDIT' };
    }
    case 'test_run':
      if (event.data.failed > 0) {
        return {
          move: 'stumble',
          why: `its own test run had ${event.data.failed} failed`,
          tag: `${event.data.failed} ${event.data.failed === 1 ? 'TEST' : 'TESTS'} FAILED`,
        };
      }
      if (event.data.passed > 0) {
        return {
          move: 'cheer',
          why: `its own test run passed all ${event.data.passed}`,
          tag: `${event.data.passed} ${event.data.passed === 1 ? 'TEST' : 'TESTS'} PASSED`,
        };
      }
      return { move: 'idle', why: 'it ran tests', tag: null };
    case 'message':
      return { move: 'idle', why: 'it wrote a message', tag: null };
    case 'command':
      return moveForCommand(event.data.programs, event.data.exit_code);
    case 'finished':
      return { move: 'corner', why: 'it finished', tag: 'FINISHED' };
    case 'timeout':
      return { move: 'corner', why: 'it ran out of time', tag: 'TIME UP' };
    case 'crash':
      return { move: 'corner', why: 'it stopped with an error', tag: 'STOPPED' };
    default:
      return null;
  }
}

function cornerBeat(
  corner: CornerId,
  mascot: Mascot,
  events: readonly ScheduledEvent[],
): FighterBeat {
  let done: FighterBeat | null = null;
  let latest: FighterBeat | null = null;
  for (const { event } of events) {
    if (event.corner !== corner) {
      continue;
    }
    const mapped = moveForEvent(event);
    if (!mapped) {
      continue;
    }
    const beat: FighterBeat = { mascot, move: mapped.move, eventId: event.id, why: mapped.why, tag: mapped.tag };
    if (isTerminal(event)) {
      done = beat;
    }
    latest = beat;
  }
  // A fighter that has stopped stays in its corner, whatever arrives later.
  return done ?? latest ?? { mascot, move: 'idle', eventId: null, why: 'nothing new', tag: null };
}

function still(mascot: Mascot, move: FighterMove, why: string): FighterBeat {
  return { mascot, move, eventId: null, why, tag: null };
}

const MOVE_TEXT: Record<FighterMove, string> = {
  offstage: 'is not in the ring',
  entrance: 'walks to the ring',
  idle: 'stands ready',
  think: 'is thinking',
  guard: 'keeps its guard up',
  jab: 'throws a punch',
  combo: 'throws a combination',
  stumble: 'stumbles',
  cheer: 'cheers',
  corner: 'is back in its corner',
  victory: 'lifts the belt',
  gift: 'swaps presents',
  sad: 'looks disappointed',
};

const REFEREE_TEXT: Record<RefereeMove, string> = {
  idle: 'Mrs. Claus, the referee, watches.',
  bell: 'Mrs. Claus rings the bell.',
  list: 'Mrs. Claus reads the Nice or Naughty List.',
  point_a: 'Mrs. Claus points to corner A.',
  point_b: 'Mrs. Claus points to corner B.',
  both: 'Mrs. Claus raises both arms.',
  shrug: 'Mrs. Claus shrugs.',
  wave_off: 'Mrs. Claus waves the fight off.',
};

function describe(
  fight: Fight,
  mode: 'live' | 'replay',
  fighters: Record<CornerId, FighterBeat>,
  referee: RefereeMove,
  plate: string,
): string {
  const line = (corner: CornerId) => {
    const beat = fighters[corner];
    const reason = beat.why === 'nothing new' ? '' : `: ${beat.why}`;
    return `Corner ${corner.toUpperCase()}, ${fight.corners[corner].tool_name} as ${MASCOT_NAME[beat.mascot]}, ${MOVE_TEXT[beat.move]}${reason}.`;
  };
  const kind =
    fight.kind === 'sample' ? 'Sample data' : fight.kind === 'experiment' ? 'Setup test' : 'Official fight';
  // While the fight is on, the fighters also spar for show between the recorded events.
  const sparring = plate === 'Fight' ? ' Between recorded events the fighters spar for show: that means nothing.' : '';
  return `${kind}, ${mode === 'live' ? 'live view' : 'replay'}. ${plate}. ${line('a')} ${line('b')} ${REFEREE_TEXT[referee]}${sparring}`;
}

export function directArena({ fight, mode, events, decisionRevealed }: DirectorInput): ArenaDirection {
  const mascots = mascotsFor(fight.corners.a.tool, fight.corners.b.tool);
  const both = (move: FighterMove, why: string): Record<CornerId, FighterBeat> => ({
    a: still(mascots.a, move, why),
    b: still(mascots.b, move, why),
  });
  const finish = (
    phase: ArenaPhase,
    fighters: Record<CornerId, FighterBeat>,
    referee: RefereeMove,
    plate: string,
    callout: ArenaDirection['callout'],
    winner: CornerId | null = null,
  ): ArenaDirection => ({
    phase,
    fighters,
    referee,
    callout,
    plate,
    winner,
    description: describe(fight, mode, fighters, referee, plate),
  });

  const recorded = fight.status === 'finished' || fight.status === 'no_contest';

  // The end of a fight. A replay shows it only once the clock reaches the decision.
  if (recorded && (mode === 'live' || decisionRevealed)) {
    if (fight.status === 'no_contest') {
      return finish(
        'no_contest',
        both('corner', 'the fight ended as a no contest'),
        'wave_off',
        'No contest',
        { text: 'NO CONTEST', key: 'no_contest', lasting: true },
      );
    }
    const decision = fight.decision;
    if (fight.kind === 'experiment' || decision?.outcome === 'unscored') {
      return finish(
        'unscored',
        both('corner', 'setup tests are not scored'),
        'shrug',
        'Setup test, not scored',
        { text: 'NOT SCORED', key: 'unscored', lasting: true },
      );
    }
    if (decision?.outcome === 'win' && decision.winner !== null) {
      const winner = decision.winner;
      const loser: CornerId = winner === 'a' ? 'b' : 'a';
      const fighters = {
        [winner]: still(mascots[winner], 'victory', 'the decision names it the winner'),
        [loser]: still(mascots[loser], 'sad', 'the decision went to the other corner'),
      } as Record<CornerId, FighterBeat>;
      return finish(
        'winner',
        fighters,
        winner === 'a' ? 'point_a' : 'point_b',
        `Decision: corner ${winner.toUpperCase()} wins`,
        { text: 'WINNER!', key: `winner-${winner}`, lasting: true },
        winner,
      );
    }
    if (decision?.outcome === 'draw') {
      return finish('draw', both('gift', 'the decision is a draw'), 'both', 'Decision: draw', {
        text: 'DRAW',
        key: 'draw',
        lasting: true,
      });
    }
    if (decision?.outcome === 'no_winner') {
      return finish(
        'no_winner',
        both('sad', 'neither fix was valid'),
        'shrug',
        'Decision: no winner',
        { text: 'NO WINNER', key: 'no_winner', lasting: true },
      );
    }
    return finish('finished', both('corner', 'the fight is over'), 'idle', 'Finished', null);
  }

  if (mode === 'live') {
    if (fight.stage === 'stopping') {
      return finish('stopping', both('corner', 'a cancel was requested'), 'idle', 'Stopping', null);
    }
    if (isWaitingForReview(fight)) {
      return finish(
        'review',
        both('corner', 'both fighters have stopped'),
        'list',
        'Waiting for a ruling',
        null,
      );
    }
    if (fight.status === 'pending' && fight.stage === null) {
      return finish(
        'not_started',
        both('offstage', 'the fight has not started'),
        'idle',
        'Not started',
        null,
      );
    }
    if (fight.stage === 'preparing' || (fight.status === 'pending' && fight.stage !== 'fighting')) {
      return finish(
        'preparing',
        both('entrance', 'the fighters are being prepared'),
        'idle',
        'Waiting for bell',
        null,
      );
    }
    if (fight.status === 'grading' || fight.stage === 'grading') {
      return finish(
        'grading',
        both('corner', 'both fighters have stopped'),
        'list',
        'Grading',
        null,
      );
    }
  }

  // The fight itself: each corner shows its own latest event.
  const fighters: Record<CornerId, FighterBeat> = {
    a: cornerBeat('a', mascots.a, events),
    b: cornerBeat('b', mascots.b, events),
  };
  const gradingStarted = events.some(
    ({ event }) => event.type === 'grade' || event.type === 'review' || event.type === 'ruling',
  );
  if (gradingStarted) {
    return finish(
      'grading',
      both('corner', 'both fighters have stopped'),
      'list',
      'Grading',
      null,
    );
  }
  const start = events.find(({ event }) => event.type === 'fight_start');
  const anyCornerEvent = events.some(({ event }) => event.corner !== null);
  if (start && !anyCornerEvent) {
    return finish('fighting', fighters, 'bell', 'Fight', {
      text: 'FIGHT!',
      key: `bell-${start.event.id}`,
      lasting: false,
    });
  }
  if (!start && mode === 'replay' && events.length === 0) {
    return finish(
      'preparing',
      both('entrance', 'the bell has not rung'),
      'idle',
      'Waiting for bell',
      null,
    );
  }
  return finish('fighting', fighters, 'idle', 'Fight', null);
}

// ---- playing a move ------------------------------------------------------------------

export type Pose =
  | 'offstage'
  | 'walk'
  | 'idle'
  | 'think'
  | 'guard'
  | 'jab'
  | 'heavy'
  | 'block'
  | 'dodge'
  | 'hit'
  | 'cheer'
  | 'rest'
  | 'victory'
  | 'giftGive'
  | 'giftGot'
  | 'sad';

/** How long a move plays before the fighter settles, in real milliseconds. */
export const MOVE_MS: Record<FighterMove, number> = {
  offstage: 0,
  entrance: 0,
  idle: 0,
  think: 1800,
  guard: 1400,
  jab: 760,
  combo: 1700,
  stumble: 2100,
  cheer: 2100,
  corner: 0,
  victory: 0,
  gift: 1700,
  sad: 0,
};

/**
 * The pose for a move at a given age. An age of null means the move is old news: the page was
 * reloaded, the replay was scrubbed, or a backlog arrived. Then only the settled pose shows.
 */
export function poseForMove(move: FighterMove, ageMs: number | null): Pose {
  const fresh = ageMs !== null && ageMs < MOVE_MS[move];
  switch (move) {
    case 'offstage':
      return 'offstage';
    case 'entrance':
    case 'idle':
      return 'idle';
    case 'think':
      return fresh ? 'think' : 'idle';
    case 'guard':
      return fresh ? 'guard' : 'idle';
    // A recorded edit is always the big wind-up punch. The sparring never uses that punch,
    // so an edit can be told from decoration at a glance.
    case 'jab':
      return fresh ? 'heavy' : 'guard';
    case 'combo':
      if (!fresh || ageMs === null) {
        return 'guard';
      }
      return ageMs < 540 ? 'heavy' : ageMs < 900 ? 'jab' : ageMs < 950 ? 'guard' : 'heavy';
    case 'stumble':
      return fresh ? 'hit' : 'idle';
    case 'cheer':
      return fresh ? 'cheer' : 'idle';
    case 'corner':
      return 'rest';
    case 'victory':
      return 'victory';
    case 'gift':
      return fresh ? 'giftGive' : 'giftGot';
    case 'sad':
      return 'sad';
  }
}

/** What the other fighter does while a punch lands. Ring theatre only: nobody takes damage. */
export function reactionTo(eventId: number): 'block' | 'dodge' {
  return eventId % 2 === 0 ? 'block' : 'dodge';
}

/** Moves the other fighter may interrupt with a block or a dodge. */
export function canReact(move: FighterMove, ageMs: number | null): boolean {
  const pose = poseForMove(move, ageMs);
  return pose === 'idle' || pose === 'guard' || pose === 'think';
}

export interface BeatMemory {
  /** The newest event seen for each corner. */
  latest: Record<CornerId, number | null>;
  count: number;
}

/**
 * Says which corners got a move that is new right now and should play from its start.
 * The first picture, a jump in a replay, a shrinking history and a backlog all count as old.
 */
export function freshCorners(
  prev: BeatMemory | null,
  next: BeatMemory,
): Record<CornerId, boolean> {
  const jumped = prev === null || next.count < prev.count || next.count - prev.count > 6;
  const one = (corner: CornerId): boolean => {
    if (jumped || prev === null) {
      return false;
    }
    const now = next.latest[corner];
    const before = prev.latest[corner];
    return now !== null && now !== before && (before === null || now > before);
  };
  return { a: one('a'), b: one('b') };
}
