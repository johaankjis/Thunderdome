// Ambient sparring: what the two fighters do in the ring while nothing is being recorded.
//
// This is decoration and nothing else. It is a pure function of a seed (the fight ID) and a
// choreography clock. It reads no event, no grade and no result, so it cannot say anything
// about progress or about who is ahead. Every routine is played once with corner A leading
// and once with corner B leading in each cycle, so both corners get exactly the same attacks,
// the same defences and the same time on the front foot.
//
// The poses that carry meaning (stumble, cheer, disappointed, victory, present, and the big
// wind-up punch of a recorded edit) are never used here. See arenaDirector.ts for those.
import type { CornerId } from '../types/api';

/** Every pose the sparring may use. None of them stands for a recorded event. */
export const SPAR_POSES = ['bounce', 'guard', 'jab', 'body', 'block', 'dodge', 'duck'] as const;
export type SparPose = (typeof SPAR_POSES)[number];

export const WARM_UP_POSES = ['stretch', 'bounce', 'gloves'] as const;
export type WarmUpPose = (typeof WARM_UP_POSES)[number];

export const ATTACKS: readonly SparPose[] = ['jab', 'body'];
export const DEFENCES: readonly SparPose[] = ['block', 'dodge', 'duck'];

/** Where both fighters stand between routines: this far from the middle of the pair. */
export const NEUTRAL = 76;

interface Step {
  ms: number;
  pose: SparPose;
  /** Distance from the middle of the pair at the end of the step. Left out: stay. */
  to?: number;
}

export interface Routine {
  name: string;
  /** The stretch of the routine in which the workshop may react, in milliseconds. */
  lively: [number, number] | null;
  lead: Step[];
  follow: Step[];
}

const s = (ms: number, pose: SparPose, to?: number): Step => ({ ms, pose, to });

// Every routine starts and ends with both fighters at NEUTRAL, and takes the same time for
// both roles. Punches are always answered by a block, a dodge or a duck: nobody is ever hit.
export const ROUTINES: readonly Routine[] = [
  {
    name: 'jab, block and answer',
    lively: null,
    lead: [s(700, 'bounce', 64), s(360, 'jab'), s(540, 'bounce', 68), s(360, 'block'), s(900, 'bounce', 84), s(1340, 'bounce', NEUTRAL)],
    follow: [s(700, 'bounce', 62), s(360, 'block'), s(540, 'bounce', 60), s(360, 'jab'), s(900, 'bounce', 70), s(1340, 'bounce', NEUTRAL)],
  },
  {
    name: 'double jab, duck and body answer',
    lively: [600, 2200],
    lead: [s(600, 'bounce', 60), s(340, 'jab'), s(340, 'jab'), s(520, 'bounce', 66), s(380, 'dodge'), s(900, 'bounce', 86), s(1520, 'bounce', NEUTRAL)],
    follow: [s(600, 'bounce', 64), s(420, 'duck'), s(360, 'block'), s(420, 'bounce', 62), s(380, 'body'), s(900, 'bounce', 70), s(1520, 'bounce', NEUTRAL)],
  },
  {
    name: 'press forward',
    lively: null,
    lead: [s(900, 'bounce', 46), s(360, 'jab'), s(700, 'bounce', 52), s(500, 'guard'), s(1340, 'bounce', NEUTRAL)],
    follow: [s(900, 'bounce', 100), s(360, 'dodge'), s(700, 'bounce', 104), s(500, 'guard'), s(1340, 'bounce', NEUTRAL)],
  },
  {
    name: 'retreat and counter',
    lively: null,
    lead: [s(1000, 'bounce', 104), s(360, 'block'), s(380, 'body'), s(800, 'bounce', 94), s(1860, 'bounce', NEUTRAL)],
    follow: [s(1000, 'bounce', 48), s(360, 'jab'), s(380, 'block'), s(800, 'bounce', 58), s(1860, 'bounce', NEUTRAL)],
  },
  {
    name: 'feints',
    lively: null,
    lead: [s(500, 'bounce', 58), s(300, 'guard'), s(500, 'bounce', 88), s(500, 'bounce', 60), s(300, 'guard'), s(1300, 'bounce', NEUTRAL)],
    follow: [s(500, 'bounce', 78), s(420, 'duck'), s(880, 'bounce', 72), s(300, 'guard'), s(1300, 'bounce', NEUTRAL)],
  },
  {
    name: 'three exchanges',
    lively: [600, 2700],
    lead: [s(600, 'bounce', 62), s(380, 'body'), s(500, 'bounce', 64), s(420, 'duck'), s(440, 'bounce', 62), s(360, 'jab'), s(800, 'bounce', 82), s(1700, 'bounce', NEUTRAL)],
    follow: [s(600, 'bounce', 62), s(380, 'block'), s(500, 'bounce', 62), s(360, 'jab'), s(500, 'bounce', 64), s(360, 'dodge'), s(800, 'bounce', 86), s(1700, 'bounce', NEUTRAL)],
  },
];

const lengthOf = (steps: Step[]) => steps.reduce((sum, step) => sum + step.ms, 0);

export function routineMs(routine: Routine): number {
  return lengthOf(routine.lead);
}

/** One full cycle: every routine twice, once led by each corner. */
export const CYCLE_MS = ROUTINES.reduce((sum, routine) => sum + routineMs(routine), 0) * 2;

// ---- a small seeded generator: the same seed always gives the same fight -----------------

function hash(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i += 1) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function generator(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export interface Slot {
  routine: number;
  lead: CornerId;
  startMs: number;
  /** How far the pair stands from the middle of the ring during this routine. */
  drift: number;
}

/** The order of one cycle. Each routine appears twice, led once by each corner. */
export function cycleOrder(seed: string, cycle: number): Slot[] {
  const random = generator(hash(`${seed}#${cycle}`));
  const slots: { routine: number; lead: CornerId }[] = [];
  ROUTINES.forEach((_, routine) => {
    slots.push({ routine, lead: 'a' }, { routine, lead: 'b' });
  });
  for (let i = slots.length - 1; i > 0; i -= 1) {
    const j = Math.floor(random() * (i + 1));
    const held = slots[i] as (typeof slots)[number];
    slots[i] = slots[j] as (typeof slots)[number];
    slots[j] = held;
  }
  // The pair wanders a little around the ring. A routine led by A stands as far to one side
  // as the same routine led by B stands to the other.
  const reach = ROUTINES.map(() => 6 + Math.floor(random() * 16));
  let startMs = 0;
  return slots.map((slot) => {
    const placed: Slot = {
      ...slot,
      startMs,
      drift: (slot.lead === 'a' ? 1 : -1) * (reach[slot.routine] ?? 0),
    };
    startMs += routineMs(ROUTINES[slot.routine] as Routine);
    return placed;
  });
}

export interface SparFighter {
  pose: SparPose;
  /** How long the fighter has been in this pose, on the choreography clock. */
  poseAgeMs: number;
  /** Distance from the middle of the pair, in art pixels. */
  dist: number;
}

export interface SparFrame {
  a: SparFighter;
  b: SparFighter;
  /** Where the middle of the pair is, relative to the middle of the ring. */
  mid: number;
  /** True while the workshop may react: elves hop and the lights shake. */
  lively: boolean;
  routine: string;
  lead: CornerId;
  /** Which routine of the whole fight this is, counted from the start of the clock. */
  index: number;
}

const ease = (t: number) => {
  const x = Math.min(1, Math.max(0, t));
  return x * x * (3 - 2 * x);
};

function walk(steps: Step[], atMs: number, from: number): SparFighter {
  let start = 0;
  let dist = from;
  for (const step of steps) {
    const end = start + step.ms;
    const to = step.to ?? dist;
    if (atMs < end) {
      return { pose: step.pose, poseAgeMs: atMs - start, dist: dist + (to - dist) * ease((atMs - start) / step.ms) };
    }
    dist = to;
    start = end;
  }
  const last = steps[steps.length - 1];
  return { pose: last?.pose ?? 'bounce', poseAgeMs: 0, dist };
}

/** The sparring picture at one moment of the choreography clock. */
export function sparAt(seed: string, clockMs: number): SparFrame {
  const clock = Math.max(0, clockMs);
  const cycle = Math.floor(clock / CYCLE_MS);
  const within = clock - cycle * CYCLE_MS;
  const order = cycleOrder(seed, cycle);
  let at = order.length - 1;
  while (at > 0 && (order[at] as Slot).startMs > within) {
    at -= 1;
  }
  const slot = order[at] as Slot;
  const routine = ROUTINES[slot.routine] as Routine;
  const local = within - slot.startMs;
  const before =
    at > 0
      ? (order[at - 1] as Slot).drift
      : cycle > 0
        ? (cycleOrder(seed, cycle - 1).pop() as Slot).drift
        : 0;
  const lead = walk(routine.lead, local, NEUTRAL);
  const follow = walk(routine.follow, local, NEUTRAL);
  return {
    a: slot.lead === 'a' ? lead : follow,
    b: slot.lead === 'a' ? follow : lead,
    // The pair moves over to this routine's place during its first second.
    mid: before + (slot.drift - before) * ease(local / 1000),
    lively: routine.lively !== null && local >= routine.lively[0] && local < routine.lively[1],
    routine: routine.name,
    lead: slot.lead,
    index: cycle * order.length + at,
  };
}

// ---- alone in the ring: the other fighter has finished -----------------------------------

const SOLO: Step[] = [
  s(700, 'bounce', 70),
  s(340, 'jab'),
  s(340, 'jab'),
  s(600, 'bounce', 86),
  s(420, 'duck'),
  s(380, 'body'),
  s(900, 'bounce', 64),
  s(400, 'guard'),
  s(360, 'jab'),
  s(1200, 'bounce', NEUTRAL),
];
export const SOLO_MS = lengthOf(SOLO);

/** Shadow-boxing. It is the same for either corner, and it never reaches the other fighter. */
export function soloAt(seed: string, clockMs: number): SparFighter {
  const shift = hash(seed) % SOLO_MS;
  return walk(SOLO, (Math.max(0, clockMs) + shift) % SOLO_MS, NEUTRAL);
}

/** How far a punch thrown on the spot reaches, in art pixels: the glove, with its small step. */
export const SOLO_REACH = 88;
/** Half the width of the referee, who stands in the middle of the ring. */
export const REFEREE_HALF = 32;

/**
 * Where a fighter left alone stands: far enough out that its gloves never cross the referee,
 * and so never reach the finished fighter in the other corner either.
 */
export function soloDistance(dist: number, ringWidth: number): number {
  const nearest = SOLO_REACH + REFEREE_HALF;
  return Math.max(nearest, Math.min(dist + 66, ringWidth / 2 - 52));
}

// ---- before the bell ---------------------------------------------------------------------

const WARM_UP: { ms: number; pose: WarmUpPose }[] = [
  { ms: 2400, pose: 'stretch' },
  { ms: 1800, pose: 'bounce' },
  { ms: 1900, pose: 'gloves' },
  { ms: 1500, pose: 'bounce' },
];
export const WARM_UP_MS = WARM_UP.reduce((sum, step) => sum + step.ms, 0);

/** Stretching, bouncing and a fuss with the gloves. No punches before the real bell. */
export function warmUpAt(
  seed: string,
  clockMs: number,
): Record<CornerId, { pose: WarmUpPose; poseAgeMs: number }> {
  const shift = hash(seed) % WARM_UP_MS;
  const one = (offset: number) => {
    let at = (Math.max(0, clockMs) + shift + offset) % WARM_UP_MS;
    for (const step of WARM_UP) {
      if (at < step.ms) {
        return { pose: step.pose, poseAgeMs: at };
      }
      at -= step.ms;
    }
    return { pose: 'bounce' as WarmUpPose, poseAgeMs: 0 };
  };
  // Both corners do the same loop, half a loop apart.
  return { a: one(0), b: one(WARM_UP_MS / 2) };
}
