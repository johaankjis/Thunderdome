// Mrs. Claus, the referee. She faces the crowd, so she is painted front on.
import { C, PAL } from './palette.mjs';
import { bend2, capsule, circle, ellipse, fluff, paint, poly, stamp, tone, union } from './raster.mjs';

const plain = (name, opts) => (x, y, hit) => tone(hit, x, y, PAL[name], opts);

const stripes = (x, y, hit) =>
  tone(hit, x, y, PAL[Math.floor((hit.u + 60) / 3) % 2 === 0 ? 'white' : 'black'], { bias: 0.1 });

const EYES = {
  smile: ['KK....KK', 'KK....KK'],
  joy: ['.KK..KK.', 'K..KK..K'],
  read: ['........', 'KK....KK'],
  stern: ['KKK..KKK', '.KK..KK.'],
};

const MOUTH = {
  smile: ['K....K', '.KKKK.'],
  joy: ['KKKKKK', 'KRRRRK', '.KKKK.'],
  read: ['.KKKK.'],
  stern: ['.KKKK.', 'K....K'],
};

const LEGEND = { K: C.ink, R: C.tongue, W: C.white, G: PAL.gold[2], g: PAL.gold[3] };

export const CLAUS_IDLE = {
  dy: 0,
  handL: [-15, -42],
  handR: [24, -44],
  bendL: 1,
  bendR: -1,
  face: 'smile',
  prop: 'bell',
  bellTilt: 0,
  headY: 0,
};

function bell(img, x, y, tilt) {
  const c = Math.cos(tilt);
  const s = Math.sin(tilt);
  const R = (dx, dy) => [x + dx * c - dy * s, y + dx * s + dy * c];
  const [hx, hy] = R(0, -3);
  const [tx, ty] = R(0, 6);
  const [b1x, b1y] = R(-9, 15);
  const [b2x, b2y] = R(9, 15);
  const [cx, cy] = R(0, 18);
  paint(img, circle(cx, cy, 3), plain('brass', { bias: -0.2 }));
  paint(img, union(capsule(hx, hy, tx, ty, 2.4), circle(tx, ty + 2, 6.5), capsule(b1x, b1y, b2x, b2y, 3.4)), plain('brass', { bias: 0.15 }));
  paint(img, poly([R(-6, 6), R(6, 6), R(9, 15), R(-9, 15)], 0.6), plain('brass', { bias: 0.2 }), { outline: null });
}

function list(img, x, y) {
  paint(img, poly([[x - 13, y], [x + 13, y], [x + 13, y + 34], [x - 13, y + 34]], 0.35), plain('paper', { bias: 0.25 }));
  paint(img, capsule(x - 14, y, x + 14, y, 2.6), plain('paper'));
  paint(img, capsule(x - 14, y + 35, x + 14, y + 35, 2.6), plain('paper', { bias: -0.1 }));
  for (let i = 0; i < 6; i += 1) {
    const ly = y + 6 + i * 5;
    img.rect(x - 9, ly, 3, 3, i % 3 === 1 ? PAL.red[2] : PAL.green[2]);
    img.rect(x - 4, ly + 1, 6 + ((i * 5) % 7), 1, PAL.paper[0]);
  }
}

export function drawClaus(img, ax, ay, pose) {
  const p = { ...CLAUS_IDLE, ...pose };
  const y0 = ay + p.dy;
  // Boots and striped stockings.
  for (const side of [-1, 1]) {
    const fx = ax + side * 8;
    paint(img, capsule(fx, y0 - 22, fx, ay - 8, 4.6, 4.2), (x, y, hit) =>
      tone(hit, x, y, PAL[Math.floor(y / 3) % 2 === 0 ? 'white' : 'red'], { bias: 0.1 }),
    );
    paint(img, union(capsule(fx, ay - 8, fx, ay - 4, 5.2), capsule(fx, ay - 4, fx + side * 4, ay - 4, 4.4)), plain('black', { bias: 0.15 }));
  }
  // Skirt with a fluffy hem.
  paint(img, poly([[ax - 13, y0 - 42], [ax + 13, y0 - 42], [ax + 24, y0 - 20], [ax - 24, y0 - 20]], 0.75), plain('red', { bias: 0.05 }));
  paint(img, fluff(ax - 23, y0 - 19, ax + 23, y0 - 19, 4.4, 8, 0.5), plain('fluff'));
  // Striped shirt, belt and bow.
  paint(img, ellipse(ax, y0 - 52, 15, 14.5), stripes);
  paint(img, capsule(ax - 13, y0 - 41, ax + 13, y0 - 41, 3), plain('black', { bias: 0.2 }));
  stamp(img, ax - 3, y0 - 44, ['GGGGGG', 'G.gg.G', 'G.gg.G', 'GGGGGG'], LEGEND);
  // Head.
  const hx = ax;
  const hy = y0 - 76 + p.headY;
  const hair = [
    [-13, 2, 6],
    [-12, -6, 6.5],
    [-6, -12, 6.5],
    [2, -14, 6.5],
    [9, -11, 6.5],
    [13, -4, 6.5],
    [13, 3, 5.5],
    [0, -20, 6.5],
    [-6, -19, 4.5],
  ].map(([dx, dy, r]) => circle(hx + dx, hy + dy, r));
  paint(img, union(...hair), plain('fluff', { bias: 0.06 }));
  paint(img, ellipse(hx, hy, 12.5, 11.5), plain('skin', { bias: 0.12 }));
  paint(img, union(circle(hx - 7, hy - 9, 4.5), circle(hx, hy - 11, 4.5), circle(hx + 7, hy - 9, 4.5)), plain('fluff', { bias: 0.12 }), { outline: null });
  // A small Santa hat, pinned at a silly angle.
  paint(img, capsule(hx + 6, hy - 19, hx + 15, hy - 30, 6.5, 2.8), plain('red'));
  paint(img, fluff(hx + 1, hy - 17, hx + 12, hy - 15, 3.2, 4, 0.3), plain('fluff'));
  paint(img, circle(hx + 17, hy - 31, 3.4), plain('fluff'));
  stamp(img, hx - 12, hy - 20, ['.GG.', 'GGGG', '.rr.'], { G: PAL.green[2], r: PAL.glove[2] });
  // Glasses, eyes, cheeks, mouth.
  stamp(img, hx - 9, hy - 4, ['.KKKK..KKKK.', 'K....KK....K', 'K....KK....K', 'K....KK....K', '.KKKK..KKKK.'], LEGEND);
  const eyes = EYES[p.face] ?? EYES.smile;
  stamp(img, hx - 7, hy - 3, [eyes[0].slice(0, 4), eyes[1].slice(0, 4)].map((r) => r.replace(/\./g, ' ')), LEGEND);
  stamp(img, hx + 2, hy - 3, [eyes[0].slice(4), eyes[1].slice(4)].map((r) => r.replace(/\./g, ' ')), LEGEND);
  stamp(img, hx - 11, hy + 2, ['bb', 'bb'], { b: C.blush });
  stamp(img, hx + 9, hy + 2, ['bb', 'bb'], { b: C.blush });
  const mouth = MOUTH[p.face] ?? MOUTH.smile;
  stamp(img, hx - 3, hy + 5, mouth, LEGEND);
  // Bow tie.
  paint(img, union(ellipse(hx - 5, y0 - 63, 4.5, 3.4, 0.3), ellipse(hx + 5, y0 - 63, 4.5, 3.4, -0.3)), plain('glove', { bias: 0.1 }));
  paint(img, circle(hx, y0 - 63, 2.2), plain('glove', { bias: 0.25 }));
  // The Nice or Naughty List hangs in front of the shirt, under the hands.
  if (p.prop === 'list') list(img, ax, y0 - 58);
  // Arms.
  const arm = (sx, target, bend, held) => {
    const a = bend2(sx, y0 - 60, ax + target[0], ay + target[1] + p.dy, 13, 12, bend);
    paint(img, union(capsule(sx, y0 - 60, a.jx, a.jy, 5.4, 4.8), capsule(a.jx, a.jy, a.ex, a.ey, 4.8, 4.4)), (x, y, hit) =>
      tone(hit, x, y, PAL[Math.floor(hit.u / 3) % 2 === 0 ? 'black' : 'white'], { bias: 0.12 }),
    );
    if (held) held(a.ex, a.ey);
    paint(img, circle(a.ex, a.ey, 4.4), plain('skin', { bias: 0.15 }));
  };
  arm(ax - 13, p.handL, p.bendL, null);
  arm(ax + 13, p.handR, p.bendR, p.prop === 'bell' ? (x, y) => bell(img, x, y - 14, p.bellTilt) : null);
}

const c = (o) => ({ ...CLAUS_IDLE, ...o });

export const CLAUS_ANIMS = {
  idle: { ms: 420, loop: true, frames: [c({}), c({ dy: 1 })] },
  // Before the bell: she holds it ready and gives it a small test swing.
  ready: {
    ms: 380,
    loop: true,
    frames: [
      c({ handR: [21, -74], bellTilt: -0.18 }),
      c({ handR: [21, -76], bellTilt: 0.18, dy: 1 }),
    ],
  },
  ring: {
    ms: 110,
    loop: true,
    frames: [
      c({ handR: [22, -92], bellTilt: -0.5, face: 'joy' }),
      c({ handR: [24, -94], bellTilt: 0.5, face: 'joy' }),
      c({ handR: [23, -93], bellTilt: 0, face: 'joy' }),
    ],
  },
  read: {
    ms: 520,
    loop: true,
    frames: [
      c({ handL: [-11, -58], handR: [11, -58], bendL: -1, bendR: 1, prop: 'list', face: 'read', headY: 2 }),
      c({ handL: [-11, -57], handR: [11, -57], bendL: -1, bendR: 1, prop: 'list', face: 'read', headY: 3 }),
    ],
  },
  pointLeft: {
    ms: 260,
    loop: true,
    frames: [
      c({ handL: [-28, -86], bendL: -1, handR: [15, -42], bendR: -1, prop: null, face: 'joy' }),
      c({ handL: [-29, -89], bendL: -1, handR: [15, -42], bendR: -1, prop: null, face: 'joy', dy: -1 }),
    ],
  },
  pointRight: {
    ms: 260,
    loop: true,
    frames: [
      c({ handR: [28, -86], bendR: 1, handL: [-15, -42], prop: null, face: 'joy' }),
      c({ handR: [29, -89], bendR: 1, handL: [-15, -42], prop: null, face: 'joy', dy: -1 }),
    ],
  },
  both: {
    ms: 280,
    loop: true,
    frames: [
      c({ handL: [-28, -84], bendL: -1, handR: [28, -84], bendR: 1, prop: null, face: 'joy' }),
      c({ handL: [-29, -87], bendL: -1, handR: [29, -87], bendR: 1, prop: null, face: 'joy', dy: -1 }),
    ],
  },
  waveOff: {
    ms: 200,
    loop: true,
    frames: [
      c({ handL: [6, -94], bendL: -1, handR: [-6, -94], bendR: 1, prop: null, face: 'stern' }),
      c({ handL: [-22, -78], bendL: -1, handR: [22, -78], bendR: 1, prop: null, face: 'stern' }),
      c({ handL: [-30, -56], bendL: -1, handR: [30, -56], bendR: 1, prop: null, face: 'stern' }),
      c({ handL: [-22, -78], bendL: -1, handR: [22, -78], bendR: 1, prop: null, face: 'stern' }),
    ],
  },
  shrug: {
    ms: 520,
    loop: true,
    frames: [
      c({ handL: [-28, -52], bendL: 1, handR: [28, -52], bendR: -1, prop: null, face: 'stern' }),
      c({ handL: [-28, -54], bendL: 1, handR: [28, -54], bendR: -1, prop: null, face: 'stern', dy: -1 }),
    ],
  },
};
