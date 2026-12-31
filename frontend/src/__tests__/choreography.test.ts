import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ATTACKS,
  CYCLE_MS,
  cycleOrder,
  DEFENCES,
  NEUTRAL,
  ROUTINES,
  routineMs,
  REFEREE_HALF,
  SOLO_MS,
  SOLO_REACH,
  soloAt,
  soloDistance,
  sparAt,
  SPAR_POSES,
  WARM_UP_MS,
  WARM_UP_POSES,
  warmUpAt,
  type SparPose,
} from '../lib/choreography';

const SEEDS = ['f_10f757c08e3a4a4e8701d3c3cd79a03f', 'f_sample_points', 'preview', ''];
const STEP = 20;

/** What one corner got out of one full cycle of sparring. */
function tally(seed: string, cycle: number) {
  const count = () => ({ attacks: 0, defences: 0, frontFootMs: 0, poseMs: {} as Record<string, number> });
  const totals = { a: count(), b: count() };
  let last: { a: SparPose | null; b: SparPose | null } = { a: null, b: null };
  let lastIndex = -1;
  for (let t = cycle * CYCLE_MS; t < (cycle + 1) * CYCLE_MS; t += STEP) {
    const frame = sparAt(seed, t);
    for (const corner of ['a', 'b'] as const) {
      const now = frame[corner];
      const started = now.pose !== last[corner] || now.poseAgeMs < STEP || frame.index !== lastIndex;
      if (started && ATTACKS.includes(now.pose)) {
        totals[corner].attacks += 1;
      }
      if (started && DEFENCES.includes(now.pose)) {
        totals[corner].defences += 1;
      }
      totals[corner].poseMs[now.pose] = (totals[corner].poseMs[now.pose] ?? 0) + STEP;
    }
    if (frame.a.dist < frame.b.dist) {
      totals.a.frontFootMs += STEP;
    } else if (frame.b.dist < frame.a.dist) {
      totals.b.frontFootMs += STEP;
    }
    last = { a: frame.a.pose, b: frame.b.pose };
    lastIndex = frame.index;
  }
  return totals;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('sparring treats both corners the same', () => {
  it.each(SEEDS)('gives both corners the same attacks, defences and time on the front foot in a cycle (%s)', (seed) => {
    for (const cycle of [0, 1, 7]) {
      const { a, b } = tally(seed, cycle);
      expect(a.attacks).toBeGreaterThan(0);
      expect(a.attacks).toBe(b.attacks);
      expect(a.defences).toBe(b.defences);
      expect(a.frontFootMs).toBeGreaterThan(0);
      expect(a.frontFootMs).toBe(b.frontFootMs);
      // Even the time spent in each single pose is the same.
      expect(a.poseMs).toEqual(b.poseMs);
    }
  });

  it('plays every routine twice in a cycle, led once by each corner', () => {
    for (const seed of SEEDS) {
      const order = cycleOrder(seed, 3);
      expect(order).toHaveLength(ROUTINES.length * 2);
      ROUTINES.forEach((_, routine) => {
        const leads = order.filter((slot) => slot.routine === routine).map((slot) => slot.lead);
        expect(leads.sort()).toEqual(['a', 'b']);
      });
    }
  });

  it('lets the pair wander as far to one side as to the other', () => {
    for (const seed of SEEDS) {
      const order = cycleOrder(seed, 2);
      expect(order.reduce((sum, slot) => sum + slot.drift, 0)).toBe(0);
    }
  });

  it('answers every punch with a block, a dodge or a duck, so that nobody is hit', () => {
    for (let t = 0; t < CYCLE_MS; t += STEP) {
      const frame = sparAt('preview', t);
      for (const [puncher, other] of [
        [frame.a, frame.b],
        [frame.b, frame.a],
      ] as const) {
        // 150 ms into a punch the glove is out.
        if (ATTACKS.includes(puncher.pose) && puncher.poseAgeMs >= 140 && puncher.poseAgeMs < 180) {
          expect(DEFENCES).toContain(other.pose);
        }
      }
    }
  });

  it('gives both roles of a routine the same length', () => {
    for (const routine of ROUTINES) {
      const follow = routine.follow.reduce((sum, step) => sum + step.ms, 0);
      expect(follow).toBe(routineMs(routine));
      expect(routineMs(routine)).toBeGreaterThanOrEqual(3000);
      expect(routineMs(routine)).toBeLessThanOrEqual(6000);
    }
  });
});

describe('sparring never uses a pose that carries meaning', () => {
  const MEANINGFUL = ['hit', 'stumble', 'cheer', 'sad', 'victory', 'giftGive', 'giftGot', 'gift', 'heavy', 'think', 'rest'];

  it('keeps to its own list of poses', () => {
    for (const pose of [...SPAR_POSES, ...WARM_UP_POSES]) {
      expect(MEANINGFUL).not.toContain(pose);
    }
    for (const seed of SEEDS) {
      for (let t = 0; t < CYCLE_MS * 2; t += 60) {
        const frame = sparAt(seed, t);
        expect(SPAR_POSES).toContain(frame.a.pose);
        expect(SPAR_POSES).toContain(frame.b.pose);
        expect(SPAR_POSES).toContain(soloAt(seed, t).pose);
      }
    }
  });

  it('throws no punch before the bell', () => {
    for (const seed of SEEDS) {
      for (let t = 0; t < WARM_UP_MS * 2; t += 50) {
        const warm = warmUpAt(seed, t);
        expect(WARM_UP_POSES).toContain(warm.a.pose);
        expect(WARM_UP_POSES).toContain(warm.b.pose);
        expect(ATTACKS as readonly string[]).not.toContain(warm.a.pose);
        expect(ATTACKS as readonly string[]).not.toContain(warm.b.pose);
      }
    }
  });

  it('gives both corners the same warm-up, half a loop apart', () => {
    const early = warmUpAt('preview', 1000);
    const later = warmUpAt('preview', 1000 + WARM_UP_MS / 2);
    expect(later.a).toEqual(early.b);
  });
});

describe('sparring is a pure function of the seed and the clock', () => {
  it('gives the same picture for the same seed and clock, without Math.random', () => {
    const random = vi.spyOn(Math, 'random');
    for (const t of [0, 1234, 51200, 99999, 3600000]) {
      expect(sparAt('f_1', t)).toEqual(sparAt('f_1', t));
      expect(soloAt('f_1', t)).toEqual(soloAt('f_1', t));
      expect(warmUpAt('f_1', t)).toEqual(warmUpAt('f_1', t));
    }
    expect(random).not.toHaveBeenCalled();
  });

  it('does not depend on what was asked before, so a seek gives the right picture at once', () => {
    const direct = sparAt('f_1', 77777);
    for (let t = 0; t < 77777; t += 5000) {
      sparAt('f_1', t);
    }
    expect(sparAt('f_1', 77777)).toEqual(direct);
  });

  it('changes the order from cycle to cycle and from fight to fight', () => {
    const order = (seed: string, cycle: number) =>
      cycleOrder(seed, cycle)
        .map((slot) => `${slot.routine}${slot.lead}`)
        .join(' ');
    const orders = new Set([0, 1, 2, 3, 4, 5].map((cycle) => order('f_1', cycle)));
    expect(orders.size).toBeGreaterThanOrEqual(5);
    expect(order('f_1', 0)).not.toBe(order('f_2', 0));
  });

  it('never plays as one short loop: a routine lasts 3 to 6 seconds and a cycle close to a minute', () => {
    expect(CYCLE_MS).toBeGreaterThan(45000);
  });
});

describe('sparring flows', () => {
  it('never snaps a fighter to another place, also between routines and cycles', () => {
    for (const seed of SEEDS) {
      let before = sparAt(seed, 0);
      for (let t = STEP; t < CYCLE_MS * 2 + 2000; t += STEP) {
        const frame = sparAt(seed, t);
        expect(Math.abs(frame.a.dist - before.a.dist)).toBeLessThan(2.5);
        expect(Math.abs(frame.b.dist - before.b.dist)).toBeLessThan(2.5);
        expect(Math.abs(frame.mid - before.mid)).toBeLessThan(2.5);
        before = frame;
      }
    }
  });

  it('keeps the fighters apart and inside the ring', () => {
    for (let t = 0; t < CYCLE_MS; t += STEP) {
      const frame = sparAt('preview', t);
      expect(frame.a.dist + frame.b.dist).toBeGreaterThanOrEqual(120);
      expect(Math.abs(frame.mid) + Math.max(frame.a.dist, frame.b.dist)).toBeLessThanOrEqual(130);
    }
  });

  it('starts every routine from the neutral stance', () => {
    const order = cycleOrder('preview', 0);
    for (const slot of order) {
      const frame = sparAt('preview', slot.startMs);
      expect(frame.a.dist).toBe(NEUTRAL);
      expect(frame.b.dist).toBe(NEUTRAL);
    }
  });

  it('keeps a lone fighter clear of the referee and of the finished fighter', () => {
    for (const ringWidth of [320, 560]) {
      for (let t = 0; t < SOLO_MS; t += STEP) {
        const dist = soloDistance(soloAt('preview', t).dist, ringWidth);
        // The glove stops short of the referee, who stands between the two corners.
        expect(dist - SOLO_REACH).toBeGreaterThanOrEqual(REFEREE_HALF);
        // The fighter itself stays inside the ring.
        expect(dist).toBeLessThanOrEqual(ringWidth / 2 - 40);
      }
    }
  });

  it('shadow-boxes the same way in either corner and stays on its own half', () => {
    for (let t = 0; t < SOLO_MS * 2; t += STEP) {
      const solo = soloAt('preview', t);
      expect(solo.dist).toBeGreaterThanOrEqual(60);
    }
    expect(soloAt('preview', 500)).toEqual(soloAt('preview', 500 + SOLO_MS));
  });
});
