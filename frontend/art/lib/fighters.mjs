// The two fighters. Both are painted facing right from one pose description, part by part.
import { C, PAL } from './palette.mjs';
import {
  bend2,
  capsule,
  circle,
  ellipse,
  fluff,
  knit,
  motif,
  paint,
  poly,
  stamp,
  tone,
  union,
} from './raster.mjs';

// ---- knit motifs -------------------------------------------------------------------------

const SNOWFLAKE = ['#..#..#', '.#.#.#.', '..###..', '#######', '..###..', '.#.#.#.', '#..#..#'];
const TREE = ['...#...', '..###..', '..###..', '.#####.', '.#####.', '#######', '#######', '...o...'];
const DEER = [
  '..........#.#.',
  '...........#..',
  '..........###.',
  '..........####',
  '.#########.#..',
  '###########...',
  '.##########...',
  '.##......##...',
  '.#.#....#.#...',
  '.#..#...#..#..',
];
const COOL_DEER = [
  '.y..y...y..y.',
  '..yy.....yy..',
  '...y.....y...',
  '..ttttttttt..',
  '.ttttttttttt.',
  '.kkkkktkkkkk.',
  '.tkkkttkkktt.',
  '..ttttttttt..',
  '...ttrrrtt...',
  '....trrrt....',
];

/** The front of Santa's sweater. `u` runs across the belly, `v` down it. Returns a ramp name. */
function santaKnit(u, v) {
  const uu = u + 40;
  if (v < -18) return 'red';
  if (v < -16) return Math.floor(uu / 2) % 2 === 0 ? 'cream' : 'red';
  if (v < -8) return motif(SNOWFLAKE, uu % 11, v + 16) === '#' ? 'cream' : 'red';
  if (v < -6) return 'green';
  if (v < -5) return Math.floor(uu / 2) % 2 === 0 ? 'gold' : 'green';
  if (v < 7) {
    if (u >= -8 && u < 6) {
      return motif(DEER, u + 8, v + 4) === '#' ? 'cream' : 'red';
    }
    const side = u < 0 ? u + 19 : u - 10;
    const m = motif(TREE, side, v + 3);
    return m === '#' ? 'green' : m === 'o' ? 'gold' : 'red';
  }
  if (v < 9) return 'cream';
  if (v < 10) return Math.floor(uu / 2) % 2 === 0 ? 'green' : 'cream';
  if (v < 19) {
    const m = motif(TREE, uu % 10, v - 10);
    return m === '#' ? 'green' : m === 'o' ? 'gold' : 'red';
  }
  if (v < 21) return Math.floor((uu + v) / 2) % 2 === 0 ? 'gold' : 'red';
  return 'red';
}

/** The front of the reindeer's sweater. */
function reindeerKnit(u, v) {
  const uu = u + 40;
  if (v < -15) return Math.floor(uu / 2) % 3 === 0 ? 'gold' : 'blue';
  if (v < -13) return 'fluff';
  if (v < -6) return motif(SNOWFLAKE, uu % 10, v + 13) === '#' ? 'fluff' : 'blue';
  if (v < -5) return 'gold';
  if (v < 6) {
    if (u >= -7 && u < 6) {
      const m = motif(COOL_DEER, u + 7, v + 5);
      return m === 't' ? 'muzzle' : m === 'k' ? 'black' : m === 'r' ? 'red' : m === 'y' ? 'gold' : 'blue';
    }
    const side = u < 0 ? u + 17 : u - 9;
    const m = motif(TREE, side, v + 3);
    return m === '#' ? 'green' : m === 'o' ? 'gold' : 'blue';
  }
  if (v < 8) {
    // A string of lights.
    const k = Math.floor(uu / 3) % 3;
    return Math.floor(uu) % 3 === 0 ? (k === 0 ? 'red' : k === 1 ? 'gold' : 'green') : 'blue';
  }
  if (v < 10) return 'fluff';
  if (v < 17) return Math.floor((uu + Math.abs(((v - 10) % 6) - 3)) / 2) % 3 === 0 ? 'gold' : 'blue';
  return 'blue';
}

/**
 * The Ugly Sweater Championship sweater: purple, and far too much of everything else.
 * Only the fighter that the decision names the winner ever wears it.
 */
export function championKnit(u, v) {
  const uu = Math.floor(u + 60);
  const vv = Math.floor(v + 40);
  if (v < -15) return Math.floor((uu + Math.abs((vv % 6) - 3)) / 2) % 2 === 0 ? 'gold' : 'purple';
  if (v < -13) return 'pink';
  if (v < -4) {
    // Baubles on strings.
    const cx = (uu % 12) - 5.5;
    const cy = v + 8;
    if (Math.abs(cx) < 1 && cy < -2) return 'gold';
    if (cx * cx + cy * cy < 11) return Math.floor(uu / 12) % 3 === 0 ? 'glove' : Math.floor(uu / 12) % 3 === 1 ? 'green' : 'gold';
    return 'purple';
  }
  if (v < -2) return Math.floor(uu / 2) % 2 === 0 ? 'green' : 'cream';
  if (v < 6) return Math.floor((uu + vv) / 3) % 2 === 0 ? 'glove' : 'fluff';
  if (v < 8) return Math.floor(uu / 2) % 2 === 0 ? 'green' : 'cream';
  if (v < 16) {
    const sx = (uu % 10) - 4.5;
    const sy = v - 12;
    return Math.abs(sx) + Math.abs(sy) < 3.2 || (Math.abs(sx) < 1 && Math.abs(sy) < 4) || (Math.abs(sy) < 1 && Math.abs(sx) < 4) ? 'gold' : 'purple';
  }
  if (v < 18) return 'pink';
  return Math.floor(uu / 3) % 2 === 0 ? 'green' : 'purple';
}

function sweaterMat(pattern, rx) {
  return (x, y, hit) => {
    const wrap = Math.asin(Math.max(-1, Math.min(1, hit.u / rx))) * rx * 0.92;
    const name = pattern(wrap, hit.v);
    return tone(hit, x, y, PAL[name], { knitAmt: 0.2, dither: 0.14 });
  };
}

/** Sleeves: stripes across the arm and a scatter of stitches. */
function sleeveMat(base, a, b) {
  return (x, y, hit) => {
    const u = Math.floor(hit.u);
    const v = Math.floor(hit.v + 40);
    let name = base;
    if (u % 9 === 2) name = a;
    else if (u % 9 === 3) name = Math.floor(v / 2) % 2 === 0 ? b : base;
    else if (u % 9 === 6 && v % 4 === 1) name = a;
    else if (u % 9 === 7 && v % 4 === 3) name = a;
    return tone(hit, x, y, PAL[name], { knitAmt: 0.2, dither: 0.14 });
  };
}

const plain = (name, opts) => (x, y, hit) => tone(hit, x, y, PAL[name], opts);

/** The reindeer's sleeves: blue, with purple, pink and gold fighting for attention. */
const loudSleeve = (x, y, hit) => {
  const u = Math.floor(hit.u);
  const v = Math.floor(hit.v + 40);
  const band = u % 12;
  const name = band < 2 ? 'gold' : band < 5 ? 'purple' : band === 5 ? 'pink' : band === 8 && v % 4 < 2 ? 'fluff' : 'blue';
  return tone(hit, x, y, PAL[name], { knitAmt: 0.2, dither: 0.14 });
};

const ribbed = (name) => (x, y, hit) =>
  tone(hit, x, y, PAL[name], { bias: Math.floor(hit.u ?? x) % 2 === 0 ? 0.12 : -0.14 });

// ---- pose --------------------------------------------------------------------------------

/**
 * A pose. Distances are pixels, x grows towards the opponent, y grows downwards.
 * Gloves are placed relative to the chest, feet relative to the spot the fighter stands on.
 */
export const STANCE = {
  hipX: 0,
  dy: 0,
  lean: 0.12,
  twist: 0,
  headX: 0,
  headY: 0,
  tilt: 0,
  gloveB: [-9, 2],
  gloveL: [31, 3],
  bendB: 1,
  bendL: 1,
  sizeB: 1,
  sizeL: 1,
  footB: [-24, 0],
  footL: [24, 0],
  face: 'grr',
  mouth: null,
  prop: null,
};

function skeleton(p, cfg, ax, ay) {
  const hip = [ax + p.hipX, ay + cfg.hip + p.dy];
  const up = [Math.sin(p.lean), -Math.cos(p.lean)];
  const fw = [Math.cos(p.lean), Math.sin(p.lean)];
  const at = (f, u) => [hip[0] + fw[0] * f + up[0] * u, hip[1] + fw[1] * f + up[1] * u];
  const chest = at(0, cfg.spine);
  const shB = at(cfg.shB + p.twist * 20, cfg.spine - 4);
  const shL = at(cfg.shL - p.twist * 16, cfg.spine - 5);
  const armB = bend2(shB[0], shB[1], chest[0] + p.gloveB[0], chest[1] + p.gloveB[1], cfg.arm1, cfg.arm2, p.bendB);
  const armL = bend2(shL[0], shL[1], chest[0] + p.gloveL[0], chest[1] + p.gloveL[1], cfg.arm1, cfg.arm2, p.bendL);
  const legB = bend2(hip[0] - 8, hip[1], ax + p.footB[0] - 3, ay + p.footB[1] - 14, cfg.leg1, cfg.leg2, -1);
  const legL = bend2(hip[0] + 8, hip[1], ax + p.footL[0] - 3, ay + p.footL[1] - 14, cfg.leg1, cfg.leg2, -1);
  return { hip, up, fw, at, chest, shB, shL, armB, armL, legB, legL };
}

// ---- shared parts ------------------------------------------------------------------------

function boot(img, fx, fy, mat, extras) {
  const shape = union(
    capsule(fx - 4, fy - 11, fx - 4, fy - 6.5, 7.4),
    capsule(fx - 3, fy - 6.5, fx + 11, fy - 5.5, 6.6, 5.6),
  );
  paint(img, shape, (x, y, hit) => (y >= fy - 2 ? extras.sole : mat(x, y, hit)));
  if (extras.laces) {
    stamp(img, fx - 1, fy - 13, ['L.L', '.L.', 'L.L', '.L.', 'L.L'], { L: extras.laces });
  }
  if (extras.toe) {
    paint(img, capsule(fx + 8, fy - 6, fx + 11, fy - 5.5, 4.6), extras.toe, { outline: null });
  }
}

function glove(img, wx, wy, dx, dy, size, mat, cuffMat) {
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;
  const rot = Math.atan2(uy, ux);
  paint(img, fluff(wx - uy * 6, wy + ux * 6, wx + uy * 6, wy - ux * 6, 4.2, 3, 0), cuffMat);
  const cx = wx + ux * 8 * size;
  const cy = wy + uy * 8 * size;
  const body = union(
    ellipse(cx, cy, 11.5 * size, 10.2 * size, rot),
    circle(cx - ux * 1 - uy * 7.5 * size * (uy > 0.3 ? -1 : 1), cy - uy * 1 - Math.abs(ux) * 7.5 * size, 4.6 * size),
  );
  paint(img, body, mat);
}

// ---- Santa -------------------------------------------------------------------------------

export const SANTA = { hip: -40, spine: 40, shB: -17, shL: 15, arm1: 17, arm2: 15, leg1: 18, leg2: 18 };

const SANTA_EYES = {
  grr: ['WWw........wWW', '.WWWw....wWWW.', '..KKKK..KKKK..', '..WWKK..WWKK..', '..WWKK..WWKK..'],
  calm: ['.WWWw....wWWW.', '..............', '..KKKK..KKKK..', '..WWKK..WWKK..', '..WWKK..WWKK..'],
  joy: ['.WWWw....wWWW.', '..............', '...KK....KK...', '..K..K..K..K..', '..............'],
  ouch: ['..............', '..K..K..K..K..', '...KK....KK...', '...KK....KK...', '..K..K..K..K..'],
  sad: ['...wWW..WWw...', '.WWWw....wWWW.', '..............', '..KKKK..KKKK..', '..WKKW..WKKW..'],
  hmm: ['.WWWw.........', '.........wWWW.', '..KKKK..KKKK..', '..WKKW..WKKW..', '..WWWW..WWWW..'],
  shut: ['.WWWw....wWWW.', '..K........K..', '...KKK..KKK...', '..K........K..', '..............'],
};

const MOUTHS = {
  grit: ['KKKKKKK', 'KTKTKTK', 'KKKKKKK'],
  yell: ['.KKKKK.', 'KTTTTTK', 'KMMMMMK', 'KMRRRMK', '.KKKKK.'],
  smile: ['K......K', 'KKTTTTKK', '.KMRRMK.', '..KKKK..'],
  oh: ['.KKK.', 'KMMMK', 'KMMMK', '.KKK.'],
  frown: ['.KKKK.', 'K....K'],
};

const FACE_LEGEND = { W: C.white, w: PAL.fluff[1], K: C.ink, T: C.tooth, M: C.mouth, R: C.tongue };

function santaHead(img, hx, hy, p) {
  const t = p.tilt;
  const k = 1.22;
  const ct = Math.cos(t) * k;
  const st = Math.sin(t) * k;
  const H = (dx, dy) => [hx + dx * ct - dy * st, hy + dx * st + dy * ct];
  // Hat, drooping backwards.
  const [h0x, h0y] = H(-1, -13);
  const [h1x, h1y] = H(-12, -23);
  const [h2x, h2y] = H(-22, -16);
  paint(img, union(capsule(h0x, h0y, h1x, h1y, 10.5 * k, 6.5 * k), capsule(h1x, h1y, h2x, h2y, 6.5 * k, 3.6 * k)), plain('red'));
  const [pmx, pmy] = H(-24, -11);
  paint(img, union(circle(pmx, pmy, 5.2 * k), circle(pmx + 2.5, pmy - 2, 3.2 * k)), plain('fluff'));
  // Beard, a cluster of soft balls.
  const beard = [
    [1, 10, 13],
    [-9, 5, 7],
    [-9, 14, 7.5],
    [-2, 21, 7.5],
    [7, 21, 7],
    [14, 14, 6.5],
    [3, 26, 5],
    [16, 7, 4.5],
  ].map(([dx, dy, r]) => {
    const [bx, by] = H(dx, dy);
    return circle(bx, by, r * k);
  });
  paint(img, union(...beard), plain('fluff', { bias: 0.08 }));
  // Face.
  const [fx, fy] = H(3, -1);
  paint(img, ellipse(fx, fy, 11 * k, 8.6 * k, t), plain('skin', { bias: 0.1 }));
  // Hat band.
  const [b0x, b0y] = H(-11, -10.5);
  const [b1x, b1y] = H(14, -13.5);
  paint(img, fluff(b0x, b0y, b1x, b1y, 4.4 * k, 6), plain('fluff', { bias: 0.1 }));
  // Eyes and brows.
  const [ex, ey] = H(3, -3.6);
  stamp(img, ex - 8, ey - 3, SANTA_EYES[p.face] ?? SANTA_EYES.grr, FACE_LEGEND);
  const [chx, chy] = H(-4, 2);
  stamp(img, chx, chy, ['.bb.', 'bbbb', '.bb.'], { b: C.blush });
  // Mouth, under the moustache.
  if (p.mouth) {
    const rows = MOUTHS[p.mouth];
    const [mx, my] = H(8, 9);
    stamp(img, mx - rows[0].length / 2, my, rows, FACE_LEGEND);
  }
  // Moustache and nose.
  const [m0x, m0y] = H(5, 6.5);
  const [m1x, m1y] = H(15, 6.5);
  paint(img, union(ellipse(m0x, m0y, 6.5 * k, 3.2 * k, t + 0.3), ellipse(m1x, m1y, 4.4 * k, 2.8 * k, t - 0.35)), plain('fluff', { bias: 0.2 }));
  const [nx, ny] = H(11.5, 1.5);
  paint(img, circle(nx, ny, 3.7 * k), plain('nose', { bias: 0.1 }));
}

function drawBelt(img, p, s) {
  if (p.prop !== 'belt') return;
  const gb = [s.chest[0] + p.gloveB[0], s.chest[1] + p.gloveB[1]];
  const gl = [s.chest[0] + p.gloveL[0], s.chest[1] + p.gloveL[1]];
  const mx = (gb[0] + gl[0]) / 2;
  const my = (gb[1] + gl[1]) / 2 - 9;
  paint(img, union(capsule(gb[0], gb[1] - 7, mx, my, 4.6), capsule(mx, my, gl[0], gl[1] - 7, 4.6)), plain('red', { bias: -0.1 }));
  paint(img, union(circle(mx - 15, my + 1, 5), circle(mx + 15, my + 1, 5)), plain('gold'));
  paint(img, ellipse(mx, my, 11.5, 9.5), plain('gold', { bias: 0.1 }));
  paint(img, circle(mx, my, 5), plain('green', { bias: 0.2 }));
  stamp(img, mx - 2, my - 2, ['.s.', 'sss', '.s.'], { s: C.star });
}

/** A wrapped present, resting on both gloves. */
function drawGift(img, p, s, ownBlue) {
  if (p.prop !== 'own' && p.prop !== 'other') return;
  const gb = [s.chest[0] + p.gloveB[0], s.chest[1] + p.gloveB[1]];
  const gl = [s.chest[0] + p.gloveL[0], s.chest[1] + p.gloveL[1]];
  const [paper, ribbon] = (p.prop === 'own') === ownBlue ? ['blue', 'gold'] : ['red', 'green'];
  const cx = Math.round((gb[0] + gl[0]) / 2 + 6);
  const top = Math.round(Math.min(gb[1], gl[1]) - 30);
  paint(img, poly([[cx - 15, top + 7], [cx + 15, top + 7], [cx + 15, top + 29], [cx - 15, top + 29]], 0.7), (x, y, hit) =>
    Math.abs(x - cx) < 3 || Math.abs(y - (top + 17)) < 2.5
      ? tone(hit, x, y, PAL[ribbon], { bias: 0.2 })
      : tone(hit, x, y, PAL[paper], { bias: 0.15 }),
  );
  paint(img, union(ellipse(cx - 6, top + 3, 6.5, 4.2, -0.4), ellipse(cx + 6, top + 3, 6.5, 4.2, 0.4)), plain(ribbon, { bias: 0.2 }));
  paint(img, circle(cx, top + 5.5, 3), plain(ribbon, { bias: 0.3 }));
}

export function drawSanta(img, ax, ay, pose) {
  const p = { ...STANCE, ...pose };
  const s = skeleton(p, SANTA, ax, ay);
  const pants = plain('red', { bias: -0.05 });
  const leg = (l, foot) => {
    const fx = ax + foot[0];
    const fy = ay + foot[1];
    paint(img, union(capsule(l === s.legB ? s.hip[0] - 8 : s.hip[0] + 8, s.hip[1], l.jx, l.jy, 10.5, 9), capsule(l.jx, l.jy, l.ex, l.ey, 9, 7.5)), pants);
    boot(img, fx, fy, plain('black', { bias: 0.12 }), { sole: PAL.black[0], laces: C.lace });
    paint(img, fluff(fx - 11, fy - 17, fx + 4, fy - 17, 4.4, 4, 0.5), plain('fluff'));
  };
  leg(s.legB, p.footB);
  leg(s.legL, p.footL);
  paint(img, ellipse(s.hip[0], s.hip[1] - 2, 19, 11, p.lean), pants);
  // Sweater.
  const tc = s.at(0, 23);
  paint(img, ellipse(tc[0], tc[1], 26.5, 27, p.lean), sweaterMat(p.champion ? championKnit : santaKnit, 26.5));
  const hemA = s.at(-21, 5);
  const hemB = s.at(21, 5);
  const hemMid = s.at(0, -2);
  paint(img, union(fluff(hemA[0], hemA[1], hemMid[0], hemMid[1], 4.8, 4, 0.4), fluff(hemMid[0], hemMid[1], hemB[0], hemB[1], 4.8, 4, 0.4)), plain('fluff'));
  // Head.
  const head = s.at(5, SANTA.spine + 18);
  santaHead(img, head[0] + p.headX, head[1] + p.headY, p);
  drawBelt(img, p, s);
  // Arms: the back hand first, the lead hand on top.
  const arm = (sh, a, size) => {
    paint(img, union(capsule(sh[0], sh[1], a.jx, a.jy, 9, 7.8), capsule(a.jx, a.jy, a.ex, a.ey, 7.8, 7)), p.champion ? sleeveMat('purple', 'gold', 'pink') : sleeveMat('red', 'cream', 'green'));
    glove(img, a.ex, a.ey, a.ex - a.jx, a.ey - a.jy, size, plain('glove', { bias: 0.1 }), plain('fluff'));
  };
  if (p.leadUnder) {
    arm(s.shL, s.armL, p.sizeL);
    arm(s.shB, s.armB, p.sizeB);
  } else {
    arm(s.shB, s.armB, p.sizeB);
    arm(s.shL, s.armL, p.sizeL);
  }
  drawGift(img, p, s, false);
}

// ---- The Rebel Reindeer ------------------------------------------------------------------

export const REINDEER = { hip: -45, spine: 38, shB: -15, shL: 13, arm1: 17, arm2: 15, leg1: 20, leg2: 20 };

const DEER_EYES = {
  grr: ['KKK....', '.KKKKK.', '.WWKK..', '.WWKK..'],
  calm: ['.KKKK..', '.......', '.WWKK..', '.WWKK..'],
  joy: ['.KKKK..', '.......', '..KK...', '.K..K..'],
  ouch: ['.......', '.K..K..', '..KK...', '.K..K..'],
  sad: ['...KKK.', '.KKK...', '.WKKW..', '.WKKW..'],
  hmm: ['.KKKK..', '.......', '.WKKW..', '.WWWW..'],
  shut: ['.KKKK..', '.K.....', '..KKK..', '.K.....'],
};

function antler(img, bx, by, H, shade) {
  const pts = [
    [0, 0],
    [-5, -9],
    [-8, -19],
    [-4, -28],
  ].map(([dx, dy]) => H(bx + dx, by + dy));
  const beam = [];
  for (let i = 0; i < pts.length - 1; i += 1) {
    beam.push(capsule(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], 3 - i * 0.4, 2.6 - i * 0.4));
  }
  const tine = (from, dx, dy, r) => {
    const a = H(bx + from[0], by + from[1]);
    const b = H(bx + from[0] + dx, by + from[1] + dy);
    beam.push(capsule(a[0], a[1], b[0], b[1], r, r - 0.6));
  };
  tine([-5, -9], 8, -5, 2.4);
  tine([-8, -19], 9, -6, 2.3);
  tine([-8, -19], -8, -4, 2.2);
  tine([-4, -28], 6, -5, 2);
  paint(img, union(...beam), plain('gold', { bias: shade }));
}

function reindeerHead(img, hx, hy, p) {
  const t = p.tilt;
  const ct = Math.cos(t);
  const st = Math.sin(t);
  const H = (dx, dy) => [hx + dx * ct - dy * st, hy + dx * st + dy * ct];
  // Far antler and ear.
  antler(img, 4, -8, H, -0.25);
  const [e0x, e0y] = H(-4, -9);
  paint(img, ellipse(e0x, e0y, 6, 3, t - 0.9), plain('fur', { bias: -0.2 }));
  // Skull and snout.
  const [sx, sy] = H(0, 0);
  const [s1x, s1y] = H(6, 2);
  const [s2x, s2y] = H(19, 7);
  paint(img, union(ellipse(sx, sy, 10.5, 9.5, t), capsule(s1x, s1y, s2x, s2y, 7.6, 5.6)), plain('fur', { bias: 0.08 }));
  const [mzx, mzy] = H(14, 10);
  paint(img, ellipse(mzx, mzy, 7.5, 3.4, t + 0.35), plain('muzzle', { bias: 0.15 }), { outline: null });
  // Near ear, with a pale inside.
  const [e1x, e1y] = H(-10, -6);
  paint(img, ellipse(e1x, e1y, 7.5, 3.8, t + 0.45), plain('fur', { bias: 0.1 }));
  paint(img, ellipse(e1x - 0.5, e1y + 0.2, 4.6, 1.7, t + 0.45), plain('muzzle', { bias: -0.1 }), { outline: null });
  // Near antler, with baubles.
  antler(img, -3, -9, H, 0.12);
  const [o1x, o1y] = H(-12, -27);
  const [o2x, o2y] = H(4, -31);
  img.rect(Math.round(o1x), Math.round(o1y) - 4, 1, 3, C.ink);
  img.rect(Math.round(o2x), Math.round(o2y) - 4, 1, 3, C.ink);
  paint(img, circle(o1x + 0.5, o1y + 2, 3.2), plain('glove', { bias: 0.15 }));
  paint(img, circle(o2x + 0.5, o2y + 2, 3.2), plain('green', { bias: 0.25 }));
  // Eye and brow.
  const [ex, ey] = H(2, -6);
  stamp(img, ex, ey, DEER_EYES[p.face] ?? DEER_EYES.grr, FACE_LEGEND);
  // Mouth along the jaw.
  if (p.mouth) {
    const rows = MOUTHS[p.mouth];
    const [mx, my] = H(9, 9);
    stamp(img, mx, my, rows, FACE_LEGEND);
  }
  // The famous nose.
  const [nx, ny] = H(23, 5);
  paint(img, circle(nx, ny, 4), plain('glove', { bias: 0.2 }));
}

export function drawReindeer(img, ax, ay, pose) {
  const p = { ...STANCE, ...pose };
  const s = skeleton(p, REINDEER, ax, ay);
  const fur = plain('fur');
  // Tail.
  paint(img, union(circle(s.hip[0] - 18, s.hip[1] + 1, 3.6), circle(s.hip[0] - 21, s.hip[1] - 2, 2.6)), plain('muzzle'));
  const leg = (l, foot, hx) => {
    const fx = ax + foot[0];
    const fy = ay + foot[1];
    paint(img, union(capsule(hx, s.hip[1], l.jx, l.jy, 8.5, 6.5), capsule(l.jx, l.jy, l.ex, l.ey, 6.5, 5.2)), fur);
    boot(img, fx, fy, plain('blue', { bias: 0.15 }), {
      sole: PAL.white[2],
      laces: C.white,
      toe: plain('white', { bias: 0.2 }),
      stripe: PAL.white[1],
    });
    paint(img, fluff(fx - 10, fy - 17, fx + 3, fy - 17, 3.2, 4, 0.3), plain('white'));
    // Shorts leg.
    const mx = hx + (l.jx - hx) * 0.62;
    const my = s.hip[1] + (l.jy - s.hip[1]) * 0.62;
    paint(img, capsule(hx, s.hip[1], mx, my, 10.5, 10), (x, y, hit) =>
      tone(hit, x, y, PAL[hit.t > 0.74 && hit.t < 0.97 ? 'white' : 'blue'], { bias: 0.02 }),
    );
  };
  leg(s.legB, p.footB, s.hip[0] - 8);
  leg(s.legL, p.footL, s.hip[0] + 8);
  paint(img, ellipse(s.hip[0], s.hip[1] - 3, 17.5, 10.5, p.lean), plain('blue', { bias: 0.02 }));
  // Sweater: a broad chest over a narrow waist.
  const tc = s.at(0, 22);
  const chest = s.at(1, 28);
  const knitMat = sweaterMat(p.champion ? championKnit : reindeerKnit, 22);
  paint(img, union(ellipse(tc[0], tc[1], 19, 22, p.lean), ellipse(chest[0], chest[1], 22, 15, p.lean)), (x, y, hit) => {
    // Both blobs share one pattern, measured from the middle of the torso.
    const dx = x + 0.5 - tc[0];
    const dy = y + 0.5 - tc[1];
    const u = dx * Math.cos(p.lean) + dy * Math.sin(p.lean);
    const v = -dx * Math.sin(p.lean) + dy * Math.cos(p.lean);
    return knitMat(x, y, { ...hit, u, v });
  });
  const hemA = s.at(-17, 3);
  const hemB = s.at(17, 3);
  paint(img, capsule(hemA[0], hemA[1], hemB[0], hemB[1], 2.8), ribbed('gold'));
  // Neck and collar.
  const neckA = s.at(3, REINDEER.spine - 2);
  const head = s.at(10, REINDEER.spine + 24);
  const hx = head[0] + p.headX;
  const hy = head[1] + p.headY;
  paint(img, capsule(neckA[0], neckA[1], hx - 2, hy + 4, 7.5, 6.5), fur);
  const colA = s.at(-7, REINDEER.spine + 1);
  const colB = s.at(12, REINDEER.spine + 1);
  paint(img, capsule(colA[0], colA[1], colB[0], colB[1], 3.8), ribbed('gold'));
  // A tinsel collar, because one colour was never going to be enough.
  const tinsel = ['green', 'gold', 'pink', 'gold', 'green', 'pink'];
  for (let i = 0; i < tinsel.length; i += 1) {
    const t = i / (tinsel.length - 1);
    paint(img, circle(colA[0] + (colB[0] - colA[0]) * t, colA[1] + (colB[1] - colA[1]) * t + (i % 2 === 0 ? -1 : 1), 3.3), plain(tinsel[i], { bias: 0.2 }));
  }
  reindeerHead(img, hx, hy, p);
  drawBelt(img, p, s);
  const arm = (sh, a, size) => {
    paint(img, union(capsule(sh[0], sh[1], a.jx, a.jy, 8.8, 7.8), capsule(a.jx, a.jy, a.ex, a.ey, 7.8, 7)), p.champion ? sleeveMat('purple', 'gold', 'pink') : loudSleeve);
    paint(img, circle(sh[0], sh[1] - 3, 5.2), plain('pink', { bias: 0.1 }));
    glove(img, a.ex, a.ey, a.ex - a.jx, a.ey - a.jy, size, plain('blueGlove', { bias: 0.1 }), ribbed('gold'));
  };
  if (p.leadUnder) {
    arm(s.shL, s.armL, p.sizeL);
    arm(s.shB, s.armB, p.sizeB);
  } else {
    arm(s.shB, s.armB, p.sizeB);
    arm(s.shL, s.armL, p.sizeL);
  }
  drawGift(img, p, s, true);
}

export { knit };
