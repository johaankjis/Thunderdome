import { useEffect, useRef, useState } from 'react';
import clausUrl from '../../assets/arena/claus.png';
import elvesUrl from '../../assets/arena/elves.png';
import fxUrl from '../../assets/arena/fx.png';
import manifest from '../../assets/arena/manifest.json';
import reindeerUrl from '../../assets/arena/reindeer.png';
import ringUrl from '../../assets/arena/ring.png';
import santaUrl from '../../assets/arena/santa.png';
import wallUrl from '../../assets/arena/wall.png';
import {
  canReact,
  freshCorners,
  MOVE_MS,
  poseForMove,
  reactionTo,
  type ArenaDirection,
  type BeatMemory,
  type FighterMove,
  type Mascot,
  type Pose,
  type RefereeMove,
} from '../../lib/arenaDirector';
import { audio, soundForMove, soundForPhase, type SoundName } from '../../lib/audio';
import { NEUTRAL, SOLO_REACH, soloAt, soloDistance, sparAt, warmUpAt } from '../../lib/choreography';
import { canvasWorks, onTick, prefersReducedMotion } from '../../lib/ticker';
import type { CornerId } from '../../types/api';

interface AnimDef {
  start: number;
  count: number;
  ms: number;
  loop: boolean;
}

const FALLBACK_ANIM: AnimDef = { start: 0, count: 1, ms: 200, loop: true };
const ANIM_TABLE = manifest.anims as Record<string, AnimDef>;
const CLAUS_TABLE = manifest.clausAnims as Record<string, AnimDef>;
const anim = (name: string): AnimDef => ANIM_TABLE[name] ?? FALLBACK_ANIM;
const clausAnim = (name: string): AnimDef => CLAUS_TABLE[name] ?? FALLBACK_ANIM;
const CELL = manifest.cell;
const CLAUS_CELL = manifest.clausCell;
const ELF = manifest.elfCell;
const FX = manifest.fxCell;
const FX_INDEX = Object.fromEntries(manifest.fx.map((name, index) => [name, index])) as Record<
  string,
  number
>;
const SCENE = manifest.scene;
const LIGHTS = manifest.lights as [number, number, number][];
const WINDOWS = manifest.windows as { x: number; y: number; w: number; h: number; r: number }[];
const LIGHT_COLORS = ['#ff5a6a', '#ffe680', '#5cc76e', '#5e98f0'];
const CONFETTI = ['#ff5a6a', '#ffe680', '#5cc76e', '#5e98f0', '#c77dff', '#ffffff'];
const CENTER = SCENE.w / 2;
const WALK_SPEED = 0.15;
const TWEEN = manifest.tween;

const smooth = (edge0: number, edge1: number, x: number): number => {
  const t = Math.min(1, Math.max(0, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
};
/** Rises between a and b, holds until c, and falls back until d. */
const bump = (x: number, a: number, b: number, c: number, d: number): number =>
  smooth(a, b, x) * (1 - smooth(c, d, x));

// Poses that only the stage uses. They are decoration and never stand for a recorded event.
type StagePose = Pose | 'bounce' | 'duck' | 'body' | 'stretch' | 'gloves' | 'nervous';

/** Moves that come from a recorded event and play on top of the sparring. */
const RECORDED: readonly FighterMove[] = ['think', 'guard', 'jab', 'combo', 'stumble', 'cheer'];

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

const POSE_ANIM: Record<StagePose, string> = {
  bounce: 'bounce',
  duck: 'duck',
  body: 'body',
  stretch: 'stretch',
  gloves: 'gloves',
  nervous: 'nervous',
  offstage: 'idle',
  walk: 'walk',
  idle: 'idle',
  think: 'think',
  guard: 'guard',
  jab: 'jab',
  heavy: 'heavy',
  block: 'block',
  dodge: 'dodge',
  hit: 'hit',
  cheer: 'cheer',
  rest: 'rest',
  victory: 'victory',
  giftGive: 'giftGive',
  giftGot: 'giftGot',
  sad: 'sad',
};

const REFEREE_ANIM: Record<RefereeMove, string> = {
  idle: 'idle',
  bell: 'ring',
  list: 'read',
  point_a: 'pointLeft',
  point_b: 'pointRight',
  both: 'both',
  shrug: 'shrug',
  wave_off: 'waveOff',
};

/** The one frame that stands for a move when nothing may move. */
const STILL: Record<FighterMove, [Pose, number]> = {
  offstage: ['offstage', 0],
  entrance: ['idle', 0],
  idle: ['idle', 0],
  think: ['think', 0],
  guard: ['guard', 0],
  jab: ['jab', 2 * TWEEN],
  combo: ['heavy', 3 * TWEEN],
  stumble: ['hit', 1 * TWEEN],
  cheer: ['cheer', 2 * TWEEN],
  corner: ['rest', 0],
  victory: ['victory', 0],
  gift: ['giftGot', 0],
  sad: ['sad', 0],
};

type Sheets = Record<'santa' | 'reindeer' | 'claus' | 'elves' | 'fx' | 'wall' | 'ring', HTMLImageElement>;

let sheetsPromise: Promise<Sheets> | null = null;

function loadSheets(): Promise<Sheets> {
  if (!sheetsPromise) {
    const urls = {
      santa: santaUrl,
      reindeer: reindeerUrl,
      claus: clausUrl,
      elves: elvesUrl,
      fx: fxUrl,
      wall: wallUrl,
      ring: ringUrl,
    };
    sheetsPromise = Promise.all(
      Object.entries(urls).map(
        ([name, url]) =>
          new Promise<[string, HTMLImageElement]>((resolve, reject) => {
            const img = new Image();
            img.onload = () => resolve([name, img]);
            img.onerror = () => reject(new Error(`Could not load ${name}`));
            img.src = url;
          }),
      ),
    ).then((pairs) => Object.fromEntries(pairs) as Sheets);
    sheetsPromise.catch(() => {
      sheetsPromise = null;
    });
  }
  return sheetsPromise;
}

interface FighterSim {
  key: string;
  move: FighterMove;
  eventId: number | null;
  /** When the move began, or null when it is old news and only its settled pose shows. */
  startedAt: number | null;
  x: number;
  targetX: number;
  pose: StagePose;
  poseAt: number;
  hitDone: boolean;
  /** The words to show at the fighter while its recorded move plays. */
  tag: string | null;
  /** A punch sound that waits for the moment the punch lands. */
  soundDue: SoundName | null;
  /** Current walking speed, so that a walk starts and stops gently. */
  speed: number;
}

interface Sim {
  fighters: Record<CornerId, FighterSim>;
  mascots: Record<CornerId, Mascot>;
  referee: RefereeMove;
  refereeAt: number;
  memory: BeatMemory | null;
  phase: string | null;
  callout: string | null;
  bursts: { x: number; y: number; at: number; big: boolean }[];
  confetti: { x: number; y: number; vy: number; sway: number; color: number; spin: number }[];
  shakeFrom: number;
  shakeUntil: number;
  cheerUntil: number;
  /** The choreography clock. It only runs while the fight plays and no recorded move does. */
  choreoMs: number;
  /** When the camera last punched in for a recorded hit. */
  zoomAt: number;
  dust: { x: number; y: number; vy: number }[];
  dustTick: number;
  now: number;
}

function spotFor(corner: CornerId, move: FighterMove, camW: number, phase: string | null = null): number {
  const side = corner === 'a' ? -1 : 1;
  switch (move) {
    case 'offstage':
      return CENTER + side * (camW / 2 + 90);
    case 'entrance':
      // Before the bell they warm up apart, so that the bell can bring them to the middle.
      return CENTER + side * (camW > 400 ? 116 : 92);
    case 'corner':
      // While the list is read they stand a step out of the corner and watch.
      return CENTER + side * (camW / 2 - (phase === 'grading' ? 98 : 64));
    case 'sad':
      return CENTER + side * (camW / 2 - 64);
    case 'victory':
      return CENTER + side * 66;
    case 'gift':
      return CENTER + side * 60;
    default:
      // A wide ring leaves room to see the referee between the fighters.
      return CENTER + side * (camW > 400 ? 78 : 64);
  }
}

function frameOf(def: AnimDef, elapsed: number): number {
  const index = Math.floor(Math.max(0, elapsed) / def.ms);
  return def.loop ? index % def.count : Math.min(def.count - 1, index);
}

export interface ArenaStageProps {
  direction: ArenaDirection;
  /** How many events are visible. A big jump means a seek, so nothing is replayed. */
  eventCount: number;
  names: Record<CornerId, string>;
  /** Official, sample data or setup test, and live or replay. Always shown on the stage. */
  kindLabel: string;
  limitLabel: string;
  /** Seeds the sparring, so that one fight always spars the same way. The fight ID. */
  seed?: string;
  /** False while a replay is paused. The sparring then stands still. */
  playing?: boolean;
  /** Goes up each time the viewer jumps in a replay. The ring then shows a settled picture. */
  seekCount?: number;
}

export function ArenaStage({
  direction,
  eventCount,
  names,
  kindLabel,
  limitLabel,
  seed = 'thunderdome',
  playing = true,
  seekCount = 0,
}: ArenaStageProps) {
  const seekRef = useRef(seekCount);
  const seedRef = useRef(seed);
  const playingRef = useRef(playing);
  const visibleRef = useRef(true);
  seedRef.current = seed;
  playingRef.current = playing;
  const boxRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const simRef = useRef<Sim | null>(null);
  const sheetsRef = useRef<Sheets | null>(null);
  const drawRef = useRef<(now: number, dt: number) => void>(() => undefined);
  const [artReady, setArtReady] = useState(false);
  const [still] = useState(prefersReducedMotion);

  // Fold the newest direction into the simulation. Nothing here reads the clock of the fight.
  useEffect(() => {
    const now = typeof performance !== 'undefined' ? performance.now() : 0;
    const camW = (boxRef.current?.clientWidth ?? 900) < 560 ? 320 : SCENE.w;
    const memory: BeatMemory = {
      latest: { a: direction.fighters.a.eventId, b: direction.fighters.b.eventId },
      count: eventCount,
    };
    const prev = simRef.current;
    // After a jump in a replay nothing counts as new: old events are not played again.
    const seeked = seekRef.current !== seekCount;
    seekRef.current = seekCount;
    const fresh = seeked ? { a: false, b: false } : freshCorners(prev?.memory ?? null, memory);
    const jumped =
      seeked || !prev || !prev.memory || eventCount < prev.memory.count || eventCount - prev.memory.count > 6;
    // The end of a fight is a state, not a backlog: when the decision comes into view its
    // ceremony plays, also after a skip. The very first picture of a page stays settled.
    const ended = ['winner', 'draw', 'no_winner', 'no_contest', 'unscored'].includes(direction.phase);
    const phaseChanged = prev !== null && prev.phase !== direction.phase && (!jumped || ended);
    // While the fight goes on, the fighters stay where the sparring left them: a recorded
    // move plays from that spot, and a seek does not throw them back to their marks.
    const stillFighting = !still && prev?.phase === 'fighting' && direction.phase === 'fighting';
    const build = (corner: CornerId): FighterSim => {
      const beat = direction.fighters[corner];
      const key = `${beat.move}:${beat.eventId ?? direction.phase}`;
      const old = prev?.fighters[corner];
      const spot = spotFor(corner, beat.move, camW, direction.phase);
      const holds = stillFighting && old !== undefined && beat.move !== 'corner' && beat.move !== 'offstage';
      const targetX = holds ? old.x : spot;
      if (old && old.key === key) {
        return { ...old, targetX: holds ? old.targetX : spot };
      }
      const isFresh = !still && (beat.eventId !== null ? fresh[corner] : phaseChanged);
      return {
        key,
        move: beat.move,
        eventId: beat.eventId,
        tag: beat.tag,
        soundDue: null,
        startedAt: isFresh ? now : null,
        x: old && (isFresh || stillFighting) ? old.x : targetX,
        targetX,
        pose: 'idle',
        poseAt: now,
        hitDone: false,
        speed: 0,
      };
    };
    const fighters = { a: build('a'), b: build('b') };
    // Sound follows the same rules as the moves: only what is new right now, never a backlog,
    // and nothing at all for the first picture of a page. Sparring makes no sound at all.
    if (prev) {
      for (const corner of ['a', 'b'] as const) {
        const beat = direction.fighters[corner];
        if (fresh[corner] && prev.fighters[corner].eventId !== beat.eventId) {
          const sound = soundForMove(beat.move);
          const drawn = !still && sheetsRef.current !== null && visibleRef.current;
          if ((sound === 'punch' || sound === 'combo') && drawn) {
            // A punch is heard when it lands, not when the event arrives.
            fighters[corner].soundDue = sound;
          } else if (sound) {
            audio.play(sound);
          }
        }
      }
      const calloutKey = direction.callout?.key ?? null;
      if (calloutKey !== null && calloutKey.startsWith('bell-') && calloutKey !== prev.callout && !jumped) {
        audio.play('bell');
      } else if (prev.phase !== direction.phase) {
        const sound = soundForPhase(direction.phase);
        if (sound) {
          audio.play(sound);
        }
      }
    }
    audio.setStage(direction.phase);
    simRef.current = {
      callout: direction.callout?.key ?? null,
      fighters,
      mascots: { a: direction.fighters.a.mascot, b: direction.fighters.b.mascot },
      referee: direction.referee,
      refereeAt: prev && prev.referee === direction.referee ? prev.refereeAt : now,
      memory,
      phase: direction.phase,
      bursts: prev?.bursts ?? [],
      confetti:
        phaseChanged && !still && (direction.phase === 'winner' || direction.phase === 'draw')
          ? Array.from({ length: direction.phase === 'winner' ? 90 : 40 }, (_, i) => ({
              x: CENTER - camW / 2 + ((i * 53) % camW),
              y: -10 - ((i * 37) % 220),
              vy: 45 + ((i * 17) % 50),
              sway: i * 1.7,
              color: i % 6,
              spin: 180 + ((i * 29) % 240),
            }))
          : direction.phase === 'winner' || direction.phase === 'draw'
            ? (prev?.confetti ?? [])
            : [],
      shakeFrom: prev?.shakeFrom ?? 0,
      shakeUntil: prev?.shakeUntil ?? 0,
      cheerUntil:
        phaseChanged && (direction.phase === 'winner' || direction.phase === 'draw')
          ? now + (direction.phase === 'winner' ? 6000 : 2400)
          : (prev?.cheerUntil ?? 0),
      choreoMs: prev?.choreoMs ?? 0,
      zoomAt: prev?.zoomAt ?? -10000,
      dust: prev?.dust ?? [],
      dustTick: prev?.dustTick ?? 0,
      now,
    };
    drawRef.current(now, 0);
  }, [direction, eventCount, still, seekCount]);

  // Leaving the ring ends its sounds and gives the music back its normal level.
  useEffect(
    () => () => {
      audio.stopStingers();
      audio.setStage(null);
    },
    [],
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    const box = boxRef.current;
    if (!canvas || !box || !canvasWorks()) {
      return undefined;
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      return undefined;
    }
    let cancelled = false;
    let visible = true;
    let camW = SCENE.w;
    let camH = SCENE.h;
    let scale = 2;

    const resize = () => {
      const width = box.clientWidth;
      if (width === 0) {
        return;
      }
      camW = width < 560 ? 320 : SCENE.w;
      camH = SCENE.h;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      scale = Math.max(1, Math.min(4, Math.ceil((width * dpr) / camW)));
      canvas.width = camW * scale;
      canvas.height = camH * scale;
      box.style.setProperty('--ring-aspect', `${camW} / ${camH}`);
      const sim = simRef.current;
      if (sim) {
        for (const corner of ['a', 'b'] as const) {
          const fighter = sim.fighters[corner];
          const target = spotFor(corner, fighter.move, camW, sim.phase);
          if (fighter.x === fighter.targetX) {
            fighter.x = target;
          }
          fighter.targetX = target;
        }
      }
      drawRef.current(performance.now(), 0);
    };

    const sprite = (
      img: HTMLImageElement,
      index: number,
      cols: number,
      cell: { w: number; h: number; ax: number; ay: number },
      x: number,
      y: number,
      flip: boolean,
    ) => {
      const sx = (index % cols) * cell.w;
      const sy = Math.floor(index / cols) * cell.h;
      // Positions snap to the screen's own pixels, not to the big art pixels, so that
      // walking and leaning glide instead of jumping a whole art pixel at a time.
      const px = Math.round(x * scale) / scale;
      const py = Math.round(y * scale) / scale;
      if (flip) {
        ctx.save();
        ctx.translate(px, 0);
        ctx.scale(-1, 1);
        ctx.drawImage(img, sx, sy, cell.w, cell.h, -cell.ax, py - cell.ay, cell.w, cell.h);
        ctx.restore();
      } else {
        ctx.drawImage(img, sx, sy, cell.w, cell.h, px - cell.ax, py - cell.ay, cell.w, cell.h);
      }
    };

    const fx = (name: string, x: number, y: number) => {
      const sheets = sheetsRef.current;
      if (sheets) {
        ctx.drawImage(sheets.fx, (FX_INDEX[name] ?? 0) * FX, 0, FX, FX, Math.round(x - FX / 2), Math.round(y - FX / 2), FX, FX);
      }
    };

    const draw = (now: number, dt: number) => {
      const sheets = sheetsRef.current;
      const sim = simRef.current;
      if (!sheets || !sim || cancelled) {
        return;
      }
      sim.now = now;
      const offsetX = (SCENE.w - camW) / 2;

      // The sparring layer. Its clock stands still while a replay is paused, and while a
      // recorded move plays: recorded events always come first.
      const sparring = sim.phase === 'fighting' && !still;
      const warming = sim.phase === 'preparing' && !still;
      // After a recorded punch the fighter holds its guard for a moment, so that the tag can
      // be read before the sparring goes on.
      const recordedNow = (fighter: FighterSim) =>
        fighter.startedAt !== null &&
        RECORDED.includes(fighter.move) &&
        now - fighter.startedAt < MOVE_MS[fighter.move] + (fighter.move === 'jab' || fighter.move === 'combo' ? 450 : 0);
      const busy: Record<CornerId, boolean> = {
        a: sparring && recordedNow(sim.fighters.a),
        b: sparring && recordedNow(sim.fighters.b),
      };
      if ((sparring || warming) && playingRef.current && !busy.a && !busy.b) {
        sim.choreoMs += dt;
      }
      const spar = sparring ? sparAt(seedRef.current, sim.choreoMs) : null;
      const warmUp = warming ? warmUpAt(seedRef.current, sim.choreoMs) : null;
      if (spar?.lively && playingRef.current && !busy.a && !busy.b) {
        // The workshop joins in: the elves hop and a little snow falls from the garland.
        sim.cheerUntil = Math.max(sim.cheerUntil, now + 250);
        const tick = Math.floor(sim.choreoMs / 260);
        if (tick !== sim.dustTick && sim.dust.length < 40) {
          sim.dustTick = tick;
          sim.dust.push({ x: CENTER - 110 + ((tick * 67 + spar.index * 31) % 220), y: 12, vy: 26 + ((tick * 13) % 20) });
        }
      }

      // Advance both fighters.
      const info = {} as Record<CornerId, { pose: StagePose; frame: number; x: number; lunge: number; lift: number; recorded: boolean }>;
      for (const corner of ['a', 'b'] as const) {
        const fighter = sim.fighters[corner];
        const otherCorner: CornerId = corner === 'a' ? 'b' : 'a';
        const other = sim.fighters[otherCorner];
        const side = corner === 'a' ? -1 : 1;
        const age = fighter.startedAt === null ? null : now - fighter.startedAt;
        // The other fighter has finished. This one goes on alone, and nothing it does, recorded
        // or not, may reach the finished fighter or the referee.
        const alone = sim.phase === 'fighting' && (other.move === 'corner' || other.move === 'offstage');
        let pose: StagePose;
        let fixedFrame: number | null = null;
        // The age of a sparring pose comes from the choreography clock, not from the wall clock.
        let sparAge: number | null = null;
        const ambient = spar !== null && !busy[corner] && fighter.move !== 'corner' && fighter.move !== 'offstage';
        if (still) {
          [pose, fixedFrame] = STILL[fighter.move];
          const standsAlone = alone && fighter.move !== 'corner' && fighter.move !== 'offstage';
          fighter.x = standsAlone ? CENTER + side * soloDistance(NEUTRAL, camW) : fighter.targetX;
        } else if (ambient && spar) {
          const part = alone ? soloAt(seedRef.current, sim.choreoMs + (corner === 'a' ? 0 : 1900)) : spar[corner];
          const narrow = camW <= 400;
          const dist = alone ? soloDistance(part.dist, camW) : clamp(part.dist * (narrow ? 0.9 : 1), 34, camW / 2 - 52);
          fighter.targetX = CENTER + (alone ? 0 : spar.mid * (narrow ? 0.5 : 1)) + side * dist;
          const gap = fighter.targetX - fighter.x;
          if (Math.abs(gap) > 26 || (fighter.pose === 'walk' && Math.abs(gap) > 5)) {
            // Too far for footwork, such as right after the bell: walk there.
            const wanted = Math.min(WALK_SPEED, 0.03 + Math.abs(gap) * 0.006);
            fighter.speed += (wanted - fighter.speed) * Math.min(1, dt / 140);
            fighter.x += Math.sign(gap) * Math.min(Math.abs(gap), fighter.speed * dt);
            pose = 'walk';
          } else {
            fighter.speed = 0;
            if (playingRef.current) {
              fighter.x += gap * (1 - Math.exp(-dt / 95));
            }
            if (busy[otherCorner]) {
              // The other fighter is in a recorded move: answer its punch, or keep moving.
              const otherPose = poseForMove(other.move, other.startedAt === null ? null : now - other.startedAt);
              if ((otherPose === 'jab' || otherPose === 'heavy') && other.eventId !== null) {
                pose = reactionTo(other.eventId);
              } else {
                pose = 'bounce';
                sparAge = now;
              }
            } else {
              pose = part.pose;
              sparAge = part.poseAgeMs;
            }
          }
        } else {
          const gap = fighter.targetX - fighter.x;
          if (Math.abs(gap) > 0.5) {
            // Speed up gently, and slow down when the spot is near.
            const wanted = Math.min(WALK_SPEED, 0.03 + Math.abs(gap) * 0.006);
            fighter.speed += (wanted - fighter.speed) * Math.min(1, dt / 140);
            fighter.x += Math.sign(gap) * Math.min(Math.abs(gap), fighter.speed * dt);
            pose = 'walk';
          } else {
            fighter.x = fighter.targetX;
            fighter.speed = 0;
            pose = poseForMove(fighter.move, age);
            const otherAge = other.startedAt === null ? null : now - other.startedAt;
            const otherPose = poseForMove(other.move, otherAge);
            if (
              (otherPose === 'jab' || otherPose === 'heavy') &&
              other.eventId !== null &&
              other.x === other.targetX &&
              canReact(fighter.move, age) &&
              fighter.move !== 'offstage'
            ) {
              pose = reactionTo(other.eventId);
            } else if (warmUp && fighter.move === 'entrance') {
              pose = warmUp[corner].pose;
              sparAge = warmUp[corner].poseAgeMs;
            } else if (sim.phase === 'grading' && pose === 'rest') {
              // Waiting for the grade. A fight that waits for a ruling rests calmly instead.
              pose = 'nervous';
            }
          }
        }
        if (pose !== fighter.pose) {
          fighter.pose = pose;
          fighter.poseAt = now;
          fighter.hitDone = false;
        }
        const def = anim(POSE_ANIM[pose]);
        const poseAge = sparAge ?? now - fighter.poseAt;
        const frame = fixedFrame ?? frameOf(def, poseAge);
        const recorded = busy[corner] || sim.phase !== 'fighting';
        // A punch steps in far enough to cross the gap, so the two really meet. The step is
        // one smooth push and pull over the life of the pose, not a jump between frames.
        const gapToOther = Math.abs(other.x - fighter.x);
        const reach = alone ? 0 : Math.max(0, gapToOther - 128);
        let lunge = 0;
        let lift = 0;
        let impactAt = Infinity;
        if (!still) {
          if ((pose === 'jab' || pose === 'body') && !recorded) {
            // A sparring punch only reaches the other fighter's guard. It lands nothing.
            // Shadow-boxing alone stays on the spot: it is never aimed at a finished fighter.
            lunge = (alone ? 7 : clamp(gapToOther - 118, 4, 36)) * bump(poseAge, 40, 170, 240, 330);
          } else if (pose === 'jab') {
            lunge = (10 + reach) * bump(poseAge, 40, 170, 240, 330);
            impactAt = 150;
          } else if (pose === 'heavy') {
            lunge = (16 + reach) * bump(poseAge, 170, 290, 420, 540) - 6 * bump(poseAge, 0, 90, 150, 240);
            impactAt = 270;
          } else if (pose === 'block') {
            lunge = -5 * bump(poseAge, 0, 90, 160, 330);
          } else if (pose === 'dodge') {
            lunge = -9 * bump(poseAge, 0, 110, 190, 330);
          } else if (pose === 'hit') {
            lunge = -6 * Math.sin(poseAge / 190) * Math.exp(-poseAge / 1500);
          } else if (pose === 'victory') {
            // The champion jumps for joy.
            lift = Math.abs(Math.sin(now / 210)) * 7;
          } else if (pose === 'cheer') {
            lift = Math.abs(Math.sin(now / 260)) * 2.5;
          } else if (pose === 'idle' || pose === 'guard' || pose === 'think' || pose === 'rest') {
            // Breathing.
            lift = Math.sin(now / 520 + (corner === 'a' ? 0 : 1.7)) * 0.9;
          }
        } else if (pose === 'jab') {
          lunge = 10 + reach;
        } else if (pose === 'heavy') {
          lunge = 16 + reach;
        }
        if (poseAge >= impactAt && !fighter.hitDone && !still) {
          fighter.hitDone = true;
          const dir = corner === 'a' ? 1 : -1;
          // Alone, the star is at the end of the fighter's own glove.
          const burstX = alone ? fighter.x + dir * (SOLO_REACH - 4) : other.x - dir * 46;
          sim.bursts.push({ x: burstX, y: SCENE.floorY - 88, at: now, big: pose === 'heavy' });
          sim.shakeFrom = now;
          sim.shakeUntil = now + (pose === 'heavy' ? 320 : 180);
          sim.zoomAt = now;
          sim.cheerUntil = Math.max(sim.cheerUntil, now + 700);
          for (let i = 0; i < 7 && sim.dust.length < 40; i += 1) {
            sim.dust.push({ x: other.x - 70 + ((i * 47 + Math.floor(now)) % 140), y: 12 + (i % 3) * 3, vy: 34 + i * 6 });
          }
          if (fighter.soundDue) {
            audio.play(fighter.soundDue);
            fighter.soundDue = null;
          }
        }
        if (pose === 'cheer' && !still) {
          sim.cheerUntil = Math.max(sim.cheerUntil, now + 300);
        }
        info[corner] = { pose, frame, x: fighter.x, lunge, lift, recorded };
      }
      sim.bursts = sim.bursts.filter((burst) => now - burst.at < 260);

      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.imageSmoothingEnabled = false;
      // A hit rocks the picture: a quick sway that dies away, a few times a second at most.
      const shaking = !still && now < sim.shakeUntil;
      const shakeLeft = shaking ? (sim.shakeUntil - now) / Math.max(1, sim.shakeUntil - sim.shakeFrom) : 0;
      const shakeX = shaking ? Math.round(Math.sin((now - sim.shakeFrom) / 22) * 2.6 * shakeLeft * scale) / scale : 0;
      // The camera punches in for a recorded hit. Sparring never moves the camera.
      const zoom = still ? 0 : 0.045 * bump(now - sim.zoomAt, 0, 60, 120, 380);
      if (zoom > 0.001) {
        ctx.translate(camW / 2, SCENE.floorY - 70);
        ctx.scale(1 + zoom, 1 + zoom);
        ctx.translate(-camW / 2, -(SCENE.floorY - 70));
      }
      ctx.translate(-offsetX + shakeX, 0);
      ctx.drawImage(sheets.wall, 0, 0);

      // Snow outside the windows.
      ctx.fillStyle = '#ffffff';
      for (const [w, win] of WINDOWS.entries()) {
        for (let i = 0; i < 9; i += 1) {
          const seed = (i * 37 + w * 101) % 97;
          const t = still ? seed * 40 : now * (0.012 + (seed % 5) * 0.002) + seed * 13;
          const px = win.x + ((seed * 7 + Math.floor(t / 23)) % win.w);
          const py = win.y + (Math.floor(t) % win.h);
          const inArch = py > win.y + win.r || Math.hypot(px - (win.x + win.r), py - (win.y + win.r)) < win.r - 1;
          if (inArch) {
            ctx.fillRect(px, py, 1, 1);
          }
        }
      }

      // Twinkling lights.
      const beat = still ? 0 : Math.floor(now / 520);
      const swinging = !still && now < sim.cheerUntil;
      for (const [lx, ly, color] of LIGHTS) {
        if ((beat + color) % 2 === 0) {
          // The bulbs swing a little while the workshop is excited.
          const swing = swinging ? Math.round(Math.sin(now / 110 + lx)) : 0;
          ctx.fillStyle = LIGHT_COLORS[color % LIGHT_COLORS.length] ?? '#ffe680';
          ctx.fillRect(lx - 1, ly + swing, 3, 3);
          ctx.fillStyle = '#fff6dc';
          ctx.fillRect(lx, ly + 1 + swing, 1, 1);
        }
      }

      // The crowd, behind the ropes.
      const cheering = !still && now < sim.cheerUntil;
      for (let i = 0; i < 10; i += 1) {
        const ex = 62 + i * 39 + (i % 2) * 5;
        const ey = 180 - (i % 3) * 6;
        const up = cheering ? (Math.floor(now / 160) + i) % 2 === 0 : !still && (Math.floor(now / 900) + i * 3) % 7 === 0;
        const hop = still ? 0 : cheering ? Math.abs(Math.sin(now / 150 + i * 1.3)) * 3 : Math.sin(now / 700 + i * 2.1) * 0.6;
        sprite(sheets.elves, (i % 2) * 2 + (up ? 1 : 0), 4, ELF, ex, ey - hop, false);
      }

      ctx.drawImage(sheets.ring, 0, 0);

      // Mrs. Claus.
      // Before the bell she gets it ready. While a ruling is awaited she stops reading.
      const refDef = clausAnim(
        sim.phase === 'preparing' && sim.referee === 'idle' && CLAUS_TABLE.ready ? 'ready' : REFEREE_ANIM[sim.referee],
      );
      const refFrame = still || sim.phase === 'review' ? 0 : frameOf(refDef, now - sim.refereeAt);
      const refBob = still ? 0 : Math.sin(now / 610) * 0.7;
      sprite(sheets.claus, refDef.start + refFrame, manifest.cols, CLAUS_CELL, CENTER, SCENE.refY + refBob, false);
      if (sim.referee === 'bell' && !still && Math.floor(now / 220) % 2 === 0) {
        fx('ding', CENTER + 24, SCENE.refY - 108);
      }
      if (sim.phase === 'review') {
        fx('question', CENTER + 22, SCENE.refY - 112 + (still ? 0 : Math.sin(now / 420) * 2));
      }

      // The fighters. Whoever is punching is drawn on top.
      const order: CornerId[] = info.a.lunge > 0 ? ['b', 'a'] : ['a', 'b'];
      for (const corner of order) {
        const fighter = sim.fighters[corner];
        const { pose, frame, x, lunge, lift, recorded } = info[corner];
        if (pose === 'offstage') {
          continue;
        }
        const mascot = sim.mascots[corner];
        const def = anim(POSE_ANIM[pose]);
        const dir = corner === 'a' ? 1 : -1;
        // The Santa sheet faces right and the reindeer sheet faces left.
        const flip = mascot === 'santa' ? corner === 'b' : corner === 'a';
        const cell = mascot === 'santa' ? CELL : { ...CELL, ax: CELL.w - CELL.ax };
        const walkingBack = pose === 'walk' && Math.sign(fighter.targetX - x) !== dir;
        const facing = walkingBack ? !flip : flip;
        if (lunge > 6 && !still && recorded) {
          // A soft after-image behind a fast punch.
          ctx.globalAlpha = 0.28;
          sprite(sheets[mascot], def.start + frame, manifest.cols, cell, x + dir * (lunge - 9), SCENE.floorY, facing);
          ctx.globalAlpha = 1;
        }
        sprite(sheets[mascot], def.start + frame, manifest.cols, cell, x + dir * lunge, SCENE.floorY - lift, facing);
        const headY = SCENE.floorY - (mascot === 'santa' ? 132 : 150);
        if (pose === 'think') {
          fx('question', x + dir * 26, headY + (still ? 0 : Math.sin(now / 300) * 2));
        } else if (pose === 'hit') {
          for (let i = 0; i < 3; i += 1) {
            const a = (still ? 0 : now / 220) + (i * Math.PI * 2) / 3;
            fx('star', x + dir * 6 + Math.cos(a) * 22, headY + 18 + Math.sin(a) * 7);
          }
          fx('cross', x - dir * 30, headY + 4);
        } else if (pose === 'cheer') {
          fx('check', x - dir * 30, headY + 6);
        } else if (pose === 'victory' && !still) {
          for (let i = 0; i < 4; i += 1) {
            const a = now / 380 + (i * Math.PI) / 2;
            fx('star', x + Math.cos(a) * 34, headY - 6 + Math.sin(a) * 12 - lift);
          }
        }
        // The tag of a recorded move, in the event's own facts. Sparring never has one.
        const tagged =
          fighter.tag !== null &&
          (still
            ? sim.phase === 'fighting'
            : // Only while the recorded move plays. It is gone before the sparring goes on.
              busy[corner] ||
              (sim.phase === 'fighting' &&
                fighter.move === 'corner' &&
                fighter.startedAt !== null &&
                now - fighter.startedAt < 1800));
        if (tagged && fighter.tag) {
          ctx.font = '15px "Jersey 15", "Courier New", monospace';
          ctx.textBaseline = 'middle';
          ctx.textAlign = 'center';
          const wide = Math.ceil(ctx.measureText(fighter.tag).width) + 10;
          const tx = clamp(x + dir * lunge, offsetX + wide / 2 + 3, offsetX + camW - wide / 2 - 3);
          const rise = still || fighter.startedAt === null ? 1 : smooth(0, 160, now - fighter.startedAt);
          const ty = headY - 4 - rise * 8;
          const bad = fighter.move === 'stumble';
          ctx.fillStyle = '#1d0d14';
          ctx.fillRect(Math.round(tx - wide / 2) - 1, Math.round(ty - 9), wide + 2, 17);
          ctx.fillStyle = bad ? '#b3122b' : fighter.move === 'jab' || fighter.move === 'combo' ? '#ffd84a' : '#fff6e6';
          ctx.fillRect(Math.round(tx - wide / 2), Math.round(ty - 8), wide, 15);
          ctx.fillStyle = bad ? '#ffffff' : '#1d0d14';
          ctx.fillText(fighter.tag, Math.round(tx), Math.round(ty));
        }
      }

      // Snow shaken loose from the garland.
      if (sim.dust.length > 0) {
        ctx.fillStyle = '#ffffff';
        for (const bit of sim.dust) {
          bit.y += (bit.vy * dt) / 1000;
          ctx.fillRect(Math.round(bit.x + Math.sin(bit.y / 9) * 2), Math.round(bit.y), 2, 2);
        }
        sim.dust = sim.dust.filter((bit) => bit.y < 150);
      }

      // Confetti for a decision that is in: it only exists in the winner and draw phases.
      if (sim.confetti.length > 0) {
        const seconds = dt / 1000;
        for (const bit of sim.confetti) {
          bit.y += bit.vy * seconds;
          const bx = bit.x + Math.sin(now / 420 + bit.sway) * 7;
          const wide = Math.abs(Math.sin(now / bit.spin + bit.sway)) * 3 + 1;
          ctx.fillStyle = CONFETTI[bit.color % CONFETTI.length] ?? '#ffe680';
          ctx.fillRect(Math.round(bx * scale) / scale, Math.round(bit.y * scale) / scale, wide, 3);
        }
        sim.confetti = sim.confetti.filter((bit) => bit.y < SCENE.floorY + 24);
      }

      for (const burst of sim.bursts) {
        const step = Math.min(2, Math.floor((now - burst.at) / 70));
        fx(`burst${burst.big ? Math.max(1, step) : step}`, burst.x, burst.y);
        if (burst.big) {
          fx('star', burst.x - 16, burst.y - 14 - step * 4);
          fx('star', burst.x + 16, burst.y - 10 - step * 5);
        }
      }
    };
    drawRef.current = draw;

    loadSheets()
      .then((sheets) => {
        if (cancelled) {
          return;
        }
        sheetsRef.current = sheets;
        setArtReady(true);
        resize();
      })
      .catch(() => {
        // The page is complete without the art: the stage keeps its plain backdrop.
      });

    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(resize) : null;
    observer?.observe(box);
    const seen =
      typeof IntersectionObserver === 'function'
        ? new IntersectionObserver((entries) => {
            visible = entries.some((entry) => entry.isIntersecting);
            visibleRef.current = visible;
          })
        : null;
    seen?.observe(box);
    const stop = still
      ? () => undefined
      : onTick((now, dt) => {
          if (visible) {
            draw(now, dt);
          }
        });

    return () => {
      cancelled = true;
      drawRef.current = () => undefined;
      observer?.disconnect();
      seen?.disconnect();
      stop();
    };
  }, [still]);

  return (
    <div
      ref={boxRef}
      className={`ring-stage${artReady ? ' ring-stage--ready' : ''}`}
      role="img"
      aria-label={`The ring. ${direction.description}`}
    >
      <span className="ring-chip" data-label={kindLabel} aria-hidden="true" />
      <canvas ref={canvasRef} className="ring-stage__canvas" aria-hidden="true" />
      <div className="ring-stage__hud" aria-hidden="true">
        <span className="ring-plate ring-plate--a" data-label={names.a} />
        <span className="ring-plate ring-plate--mid" data-top={limitLabel} data-label={direction.plate} />
        <span className="ring-plate ring-plate--b" data-label={names.b} />
        {direction.phase === 'preparing' ? (
          // The pre-fight card. Everything on it is real: the two names and the time limit.
          <span className="ring-card">
            <span className="ring-card__top" data-label="Tonight's main event" />
            <span className="ring-card__names">
              <span className="ring-card__name ring-card__name--a" data-label={names.a} />
              <span className="ring-card__vs" data-label="VS" />
              <span className="ring-card__name ring-card__name--b" data-label={names.b} />
            </span>
            <span className="ring-card__clock" data-label={limitLabel.replace(/ limit$/, '')} />
            <span className="ring-card__wait" data-label="On the clock. Waiting for the bell" />
          </span>
        ) : null}
        {direction.callout ? (
          <span
            key={direction.callout.key}
            className={`ring-callout${direction.callout.lasting ? ' ring-callout--lasting' : ' ring-callout--bell'}`}
            data-label={direction.callout.text}
            data-ready="READY?"
          />
        ) : null}
      </div>
    </div>
  );
}
