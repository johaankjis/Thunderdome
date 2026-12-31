// Key frames for both fighters. Each animation is a list of poses on top of the guard.
// `ms` is how long one frame is held, `loop` says whether it repeats.
import { STANCE } from './fighters.mjs';

const G = { ...STANCE, gloveB: [-9, 2], gloveL: [31, 3] };
const f = (o) => ({ ...G, ...o });
const UP = { bendB: -1 };

export const ANIMS = {
  walk: {
    ms: 130,
    loop: true,
    frames: [
      f({ lean: 0.06, dy: -2, footB: [-14, 0], footL: [14, 0], gloveB: [-12, 34], gloveL: [21, 33], face: 'calm' }),
      f({ lean: 0.06, dy: -4, footB: [-2, -6], footL: [4, 0], gloveB: [-17, 35], gloveL: [15, 35], face: 'calm' }),
      f({ lean: 0.06, dy: -2, footB: [14, 0], footL: [-14, 0], gloveB: [-23, 33], gloveL: [9, 34], face: 'calm' }),
      f({ lean: 0.06, dy: -4, footB: [4, 0], footL: [-2, -6], gloveB: [-17, 35], gloveL: [15, 35], face: 'calm' }),
    ],
  },
  idle: {
    ms: 170,
    loop: true,
    frames: [
      f({ gloveB: [-9, 6], gloveL: [29, 7], face: 'calm' }),
      f({ dy: 2, gloveB: [-9, 7], gloveL: [29, 9], face: 'calm' }),
      f({ gloveB: [-9, 6], gloveL: [29, 7], face: 'calm' }),
      f({ dy: -2, gloveB: [-9, 4], gloveL: [29, 5], face: 'calm' }),
    ],
  },
  guard: {
    ms: 220,
    loop: true,
    frames: [
      f({ dy: 3, lean: 0.2, gloveB: [-2, -7], gloveL: [24, -8] }),
      f({ dy: 4, lean: 0.22, gloveB: [-1, -6], gloveL: [25, -7] }),
    ],
  },
  think: {
    ms: 320,
    loop: true,
    frames: [
      f({ dy: -3, lean: -0.02, tilt: -0.12, footB: [-15, 0], footL: [15, 0], gloveB: [2, 17], gloveL: [21, 5], face: 'hmm' }),
      f({ dy: -3, lean: -0.02, tilt: -0.05, footB: [-15, 0], footL: [15, 0], gloveB: [2, 17], gloveL: [20, 7], face: 'hmm' }),
      f({ dy: -2, lean: 0, tilt: 0.04, footB: [-15, 0], footL: [15, 0], gloveB: [3, 17], gloveL: [21, 4], face: 'hmm' }),
    ],
  },
  jab: {
    ms: 80,
    loop: false,
    frames: [
      f({ hipX: -4, lean: 0.02, gloveL: [16, 0], gloveB: [-8, 0] }),
      f({ hipX: 5, lean: 0.28, twist: -0.3, gloveL: [50, -6], sizeL: 1.12, footL: [29, 0], mouth: 'yell' }),
      f({ hipX: 8, lean: 0.34, twist: -0.4, gloveL: [57, -6], sizeL: 1.24, footL: [31, 0], mouth: 'yell' }),
      f({ hipX: 4, lean: 0.2, gloveL: [38, -2], mouth: 'grit' }),
    ],
  },
  heavy: {
    ms: 90,
    loop: false,
    frames: [
      f({ hipX: -5, lean: -0.12, dy: 2, gloveB: [-26, -6], gloveL: [24, 4], mouth: 'grit' }),
      f({ hipX: -8, lean: -0.2, dy: 4, gloveB: [-32, 2], sizeB: 1.1, gloveL: [22, 2], mouth: 'grit' }),
      f({ hipX: 2, lean: 0.15, twist: 0.5, gloveB: [8, -24], sizeB: 1.15, gloveL: [26, 8], mouth: 'yell', leadUnder: true }),
      f({ hipX: 14, lean: 0.44, twist: 1, dy: 2, gloveB: [50, -4], sizeB: 1.32, gloveL: [0, 10], footB: [-18, -3], footL: [32, 0], mouth: 'yell', leadUnder: true }),
      f({ hipX: 16, lean: 0.52, twist: 1, dy: 4, gloveB: [40, 12], sizeB: 1.15, gloveL: [-2, 8], footB: [-14, -2], footL: [32, 0], mouth: 'yell', leadUnder: true }),
      f({ hipX: 8, lean: 0.25, twist: 0.4, gloveB: [8, 4], gloveL: [24, 4], mouth: 'grit' }),
    ],
  },
  block: {
    ms: 110,
    loop: false,
    frames: [
      f({ hipX: -3, lean: -0.05, dy: 1, gloveB: [6, -13], gloveL: [21, -11], face: 'shut' }),
      f({ hipX: -8, lean: -0.15, dy: 3, gloveB: [7, -13], gloveL: [22, -11], face: 'shut' }),
      f({ hipX: -5, lean: -0.08, dy: 2, gloveB: [6, -12], gloveL: [21, -10], face: 'shut' }),
    ],
  },
  dodge: {
    ms: 110,
    loop: false,
    frames: [
      f({ hipX: -5, lean: -0.28, gloveB: [-10, 8], gloveL: [24, 10], face: 'hmm' }),
      f({ hipX: -10, lean: -0.52, dy: 2, headX: -2, gloveB: [-12, 10], gloveL: [22, 12], footL: [20, 0], face: 'hmm', mouth: 'oh' }),
      f({ hipX: -6, lean: -0.25, gloveB: [-10, 6], gloveL: [26, 8], face: 'calm' }),
    ],
  },
  hit: {
    ms: 150,
    loop: true,
    frames: [
      f({ lean: -0.3, hipX: -4, tilt: -0.25, gloveB: [-26, -20], gloveL: [22, -26], footL: [18, -9], face: 'ouch', mouth: 'oh', ...UP }),
      f({ lean: 0.3, hipX: 6, dy: 5, tilt: 0.3, gloveB: [-16, 30], gloveL: [30, 22], footL: [26, 0], footB: [-18, -6], face: 'ouch', mouth: 'oh' }),
      f({ lean: -0.18, hipX: -6, dy: 2, tilt: -0.3, gloveB: [-28, 4], gloveL: [26, -14], footB: [-22, 0], footL: [10, -8], face: 'ouch', mouth: 'oh', ...UP }),
      f({ lean: 0.1, dy: 3, tilt: 0.2, gloveB: [-16, 32], gloveL: [20, 30], face: 'ouch', mouth: 'frown' }),
    ],
  },
  cheer: {
    ms: 140,
    loop: true,
    frames: [
      f({ dy: 5, lean: 0.05, gloveB: [-6, 10], gloveL: [22, 10], face: 'joy', mouth: 'smile' }),
      f({ dy: -8, lean: 0, footB: [-20, -7], footL: [20, -7], gloveB: [-22, -30], gloveL: [24, -30], face: 'joy', mouth: 'smile', ...UP }),
      f({ dy: -3, lean: 0, footB: [-22, -2], footL: [22, -2], gloveB: [-24, -28], gloveL: [26, -28], face: 'joy', mouth: 'smile', ...UP }),
      f({ dy: 2, lean: 0.03, gloveB: [-22, -24], gloveL: [24, -24], face: 'joy', mouth: 'smile', ...UP }),
    ],
  },
  sad: {
    ms: 420,
    loop: true,
    frames: [
      f({ lean: 0.26, dy: 3, headY: 4, tilt: 0.28, footB: [-14, 0], footL: [14, 0], gloveB: [-15, 35], gloveL: [15, 35], face: 'sad', mouth: 'frown' }),
      f({ lean: 0.3, dy: 5, headY: 5, tilt: 0.32, footB: [-14, 0], footL: [14, 0], gloveB: [-14, 35], gloveL: [16, 35], face: 'sad', mouth: 'frown' }),
    ],
  },
  victory: {
    ms: 160,
    loop: true,
    frames: [
      f({ lean: 0, dy: 2, footB: [-18, 0], footL: [18, 0], gloveB: [-27, -30], gloveL: [31, -30], prop: 'belt', champion: true, face: 'joy', mouth: 'smile', ...UP }),
      f({ lean: 0, dy: -6, footB: [-18, -5], footL: [18, -5], gloveB: [-27, -32], gloveL: [31, -32], prop: 'belt', champion: true, face: 'joy', mouth: 'smile', ...UP }),
      f({ lean: 0, dy: -2, footB: [-19, 0], footL: [19, 0], gloveB: [-27, -31], gloveL: [31, -31], prop: 'belt', champion: true, face: 'joy', mouth: 'smile', ...UP }),
    ],
  },
  giftGive: {
    ms: 260,
    loop: true,
    frames: [
      f({ lean: 0.2, hipX: 4, twist: 0.7, gloveB: [20, 16], gloveL: [36, 16], prop: 'own', face: 'joy', mouth: 'smile' }),
      f({ lean: 0.24, hipX: 6, twist: 0.7, gloveB: [23, 14], gloveL: [39, 14], prop: 'own', face: 'joy', mouth: 'smile' }),
    ],
  },
  giftGot: {
    ms: 200,
    loop: true,
    frames: [
      f({ lean: 0, dy: 1, footB: [-18, 0], footL: [18, 0], gloveB: [-18, -22], gloveL: [24, -22], prop: 'other', face: 'joy', mouth: 'smile', ...UP }),
      f({ lean: 0, dy: -3, footB: [-18, 0], footL: [18, 0], gloveB: [-18, -24], gloveL: [24, -24], prop: 'other', face: 'joy', mouth: 'smile', ...UP }),
    ],
  },
  rest: {
    ms: 480,
    loop: true,
    frames: [
      f({ lean: 0.03, dy: -3, footB: [-13, 0], footL: [13, 0], gloveB: [-17, 35], gloveL: [15, 35], face: 'calm' }),
      f({ lean: 0.03, dy: -1, footB: [-13, 0], footL: [13, 0], gloveB: [-17, 36], gloveL: [15, 36], face: 'calm' }),
    ],
  },
  // ---- Decoration only. These poses never stand for a recorded event. ----------------------
  // On the toes with the guard up: the footwork between everything else.
  bounce: {
    ms: 110,
    loop: true,
    frames: [
      f({ dy: 2, lean: 0.16, gloveB: [-3, -5], gloveL: [25, -6], face: 'calm' }),
      f({ dy: -3, lean: 0.14, gloveB: [-3, -7], gloveL: [25, -8], footB: [-22, -3], footL: [22, -3], face: 'calm' }),
      f({ dy: -5, lean: 0.14, gloveB: [-4, -8], gloveL: [24, -9], footB: [-20, -5], footL: [20, -5], face: 'calm' }),
      f({ dy: -1, lean: 0.16, gloveB: [-3, -6], gloveL: [25, -7], footB: [-23, -1], footL: [23, -1], face: 'calm' }),
    ],
  },
  duck: {
    ms: 95,
    loop: false,
    frames: [
      f({ dy: 6, lean: 0.3, gloveB: [0, -2], gloveL: [24, -2], face: 'hmm' }),
      f({ dy: 16, lean: 0.5, headY: 3, gloveB: [4, 4], gloveL: [24, 4], footB: [-26, 0], footL: [26, 0], face: 'shut' }),
      f({ dy: 18, lean: 0.52, headY: 4, gloveB: [4, 5], gloveL: [24, 5], footB: [-26, 0], footL: [26, 0], face: 'shut' }),
      f({ dy: 8, lean: 0.3, gloveB: [0, -2], gloveL: [24, -3], face: 'calm' }),
    ],
  },
  // A low straight punch, for variety beside the jab.
  body: {
    ms: 85,
    loop: false,
    frames: [
      f({ hipX: -3, dy: 5, lean: 0.2, gloveL: [18, 10], gloveB: [-4, -4] }),
      f({ hipX: 5, dy: 9, lean: 0.4, twist: -0.3, gloveL: [48, 16], sizeL: 1.1, footL: [29, 0], gloveB: [-2, -6], mouth: 'grit' }),
      f({ hipX: 7, dy: 10, lean: 0.44, twist: -0.35, gloveL: [54, 17], sizeL: 1.18, footL: [30, 0], gloveB: [-2, -6], mouth: 'grit' }),
      f({ hipX: 3, dy: 6, lean: 0.26, gloveL: [34, 8], gloveB: [-3, -5] }),
    ],
  },
  // Before the bell: a stretch, and a fuss with the gloves.
  stretch: {
    ms: 270,
    loop: true,
    frames: [
      f({ lean: -0.1, tilt: -0.1, dy: -2, footB: [-18, 0], footL: [18, 0], gloveB: [-14, -34], gloveL: [18, -36], face: 'calm', ...UP }),
      f({ lean: 0.05, dy: -3, footB: [-18, 0], footL: [18, 0], gloveB: [-8, -38], gloveL: [24, -38], face: 'calm', ...UP }),
      f({ lean: 0.22, tilt: 0.1, dy: -2, footB: [-18, 0], footL: [18, 0], gloveB: [0, -36], gloveL: [32, -32], face: 'calm', ...UP }),
      f({ lean: 0.05, dy: -3, footB: [-18, 0], footL: [18, 0], gloveB: [-8, -38], gloveL: [24, -38], face: 'calm', ...UP }),
    ],
  },
  gloves: {
    ms: 240,
    loop: true,
    frames: [
      f({ lean: 0.1, footB: [-18, 0], footL: [18, 0], gloveB: [8, 8], gloveL: [18, 8], face: 'calm' }),
      f({ lean: 0.12, dy: 1, footB: [-18, 0], footL: [18, 0], gloveB: [11, 9], gloveL: [15, 7], face: 'calm' }),
      f({ lean: 0.1, footB: [-18, 0], footL: [18, 0], gloveB: [8, 6], gloveL: [18, 10], face: 'hmm' }),
    ],
  },
  // Waiting for the grade: gloves at the mouth, shifting from foot to foot.
  nervous: {
    ms: 300,
    loop: true,
    frames: [
      f({ lean: 0.08, hipX: -2, footB: [-15, 0], footL: [15, 0], gloveB: [4, -6], gloveL: [18, -6], face: 'hmm', mouth: 'oh' }),
      f({ lean: 0.08, dy: 1, footB: [-15, 0], footL: [15, -2], gloveB: [5, -7], gloveL: [17, -5], tilt: -0.06, face: 'hmm', mouth: 'grit' }),
      f({ lean: 0.1, hipX: 2, footB: [-15, 0], footL: [15, 0], gloveB: [4, -5], gloveL: [18, -7], tilt: 0.06, face: 'hmm', mouth: 'oh' }),
      f({ lean: 0.08, dy: 1, footB: [-15, -2], footL: [15, 0], gloveB: [5, -6], gloveL: [17, -6], face: 'hmm', mouth: 'grit' }),
    ],
  },
};
