// The workshop arena: back wall, ring, crowd, effects and prizes.
import { C, PAL } from './palette.mjs';
import { championKnit } from './fighters.mjs';
import { capsule, circle, ellipse, fluff, hex, Img, knit, motif, paint, poly, stamp, tone, union } from './raster.mjs';

export const SCENE = { w: 480, h: 270, floorY: 236, refY: 208 };

const plain = (name, opts) => (x, y, hit) => tone(hit, x, y, PAL[name], opts);
const B4 = [
  [0, 8, 2, 10],
  [12, 4, 14, 6],
  [3, 11, 1, 9],
  [15, 7, 13, 5],
];
const dith = (x, y) => (B4[y & 3][x & 3] + 0.5) / 16;

const FONT = {
  A: ['.###.', '#...#', '#...#', '#####', '#...#', '#...#', '#...#'],
  D: ['####.', '#...#', '#...#', '#...#', '#...#', '#...#', '####.'],
  E: ['#####', '#....', '#....', '####.', '#....', '#....', '#####'],
  G: ['.###.', '#...#', '#....', '#.###', '#...#', '#...#', '.###.'],
  H: ['#...#', '#...#', '#...#', '#####', '#...#', '#...#', '#...#'],
  L: ['#....', '#....', '#....', '#....', '#....', '#....', '#####'],
  M: ['#...#', '##.##', '#.#.#', '#.#.#', '#...#', '#...#', '#...#'],
  N: ['#...#', '##..#', '#.#.#', '#..##', '#...#', '#...#', '#...#'],
  O: ['.###.', '#...#', '#...#', '#...#', '#...#', '#...#', '.###.'],
  R: ['####.', '#...#', '#...#', '####.', '#.#..', '#..#.', '#...#'],
  S: ['.####', '#....', '#....', '.###.', '....#', '....#', '####.'],
  T: ['#####', '..#..', '..#..', '..#..', '..#..', '..#..', '..#..'],
  U: ['#...#', '#...#', '#...#', '#...#', '#...#', '#...#', '.###.'],
  W: ['#...#', '#...#', '#...#', '#.#.#', '#.#.#', '##.##', '#...#'],
  Y: ['#...#', '#...#', '.#.#.', '..#..', '..#..', '..#..', '..#..'],
  ' ': ['.....', '.....', '.....', '.....', '.....', '.....', '.....'],
};

function text(img, str, x, y, scale, color, shadow) {
  let cx = x;
  for (const ch of str) {
    const g = FONT[ch] ?? FONT[' '];
    for (let pass = shadow ? 0 : 1; pass < 2; pass += 1) {
      for (let j = 0; j < 7; j += 1) {
        for (let i = 0; i < 5; i += 1) {
          if (g[j][i] !== '#') continue;
          const off = pass === 0 ? 1 : 0;
          img.rect(cx + i * scale + off, y + j * scale + off, scale, scale, pass === 0 ? shadow : color);
        }
      }
    }
    cx += 6 * scale;
  }
}

const textWidth = (str, scale) => str.length * 6 * scale - scale;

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

function knitRect(img, x0, y0, w, h, fn) {
  for (let y = y0; y < y0 + h; y += 1) {
    for (let x = x0; x < x0 + w; x += 1) {
      const name = fn(x - x0, y - y0);
      if (!name) continue;
      const k = knit(x, y);
      const r = PAL[name];
      img.set(x, y, k > 0 ? r[3] : k < 0 ? r[1] : r[2]);
    }
  }
}

function pineTree(img, cx, base, h, w, snowy) {
  const tiers = 4;
  for (let t = 0; t < tiers; t += 1) {
    const top = base - h + (t * h) / (tiers + 1);
    const bottom = base - h + ((t + 2) * h) / (tiers + 1);
    const half = (w / 2) * ((t + 1.4) / (tiers + 0.4));
    paint(img, poly([[cx, top], [cx + half, bottom], [cx - half, bottom]], 0.9), plain('pine', { bias: 0.1 }), { outline: snowy ? null : C.out });
    if (snowy) paint(img, poly([[cx, top], [cx + half * 0.5, top + (bottom - top) * 0.45], [cx - half * 0.5, top + (bottom - top) * 0.45]], 0.5), plain('white', { bias: 0.3 }), { outline: null });
  }
}

function window(img, cx, top, bottom, half) {
  // Frame.
  const frame = union(circle(cx, top + half, half + 4), poly([[cx - half - 4, top + half], [cx + half + 4, top + half], [cx + half + 4, bottom + 3], [cx - half - 4, bottom + 3]], 0.4));
  paint(img, frame, plain('woodLight', { bias: 0.1 }));
  // Night outside.
  const inside = (x, y) => (y >= top + half ? Math.abs(x - cx) < half && y < bottom : Math.hypot(x - cx, y - (top + half)) < half);
  for (let y = top; y < bottom; y += 1) {
    for (let x = cx - half; x < cx + half; x += 1) {
      if (!inside(x + 0.5, y + 0.5)) continue;
      const t = (y - top) / (bottom - top) + (dith(x, y) - 0.5) * 0.3;
      img.set(x, y, PAL.night[t < 0.3 ? 0 : t < 0.62 ? 1 : t < 0.9 ? 2 : 3]);
    }
  }
  const pane = new Img(img.w, img.h);
  pineTree(pane, cx - half * 0.45, bottom - 2, (bottom - top) * 0.62, half * 0.9, true);
  pineTree(pane, cx + half * 0.5, bottom - 4, (bottom - top) * 0.45, half * 0.7, true);
  paint(pane, union(ellipse(cx - half * 0.4, bottom + 2, half * 0.9, 8), ellipse(cx + half * 0.5, bottom + 3, half * 0.8, 8)), plain('white', { bias: 0.2 }), { outline: null });
  for (let y = top; y < bottom; y += 1) {
    for (let x = cx - half; x < cx + half; x += 1) {
      if (pane.alpha(x, y) && inside(x + 0.5, y + 0.5)) img.set(x, y, pane.get(x, y));
    }
  }
  // Bars and sill.
  img.rect(cx - 1, top, 3, bottom - top, PAL.woodLight[1]);
  img.rect(cx - half, top + half + 6, half * 2, 3, PAL.woodLight[1]);
  img.rect(cx, top, 1, bottom - top, PAL.woodLight[3]);
  paint(img, fluff(cx - half - 4, bottom + 1, cx + half + 4, bottom + 1, 3.6, Math.round(half / 3), 0.6), plain('fluff'), { outline: C.out });
  return { x: cx - half, y: top, w: half * 2, h: bottom - top, r: half };
}

function gift(img, x, y, w, h, paper, ribbon) {
  paint(img, poly([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], 0.6), (px, py, hit) =>
    Math.abs(px - Math.round(x + w / 2)) < 2 ? tone(hit, px, py, PAL[ribbon], { bias: 0.2 }) : tone(hit, px, py, PAL[paper], { bias: 0.1 }),
  );
  paint(img, union(ellipse(x + w / 2 - 3, y - 2, 3.4, 2.2, -0.4), ellipse(x + w / 2 + 3, y - 2, 3.4, 2.2, 0.4)), plain(ribbon, { bias: 0.25 }));
}

function wreath(img, cx, cy) {
  const balls = [];
  for (let i = 0; i < 12; i += 1) {
    const a = (i / 12) * Math.PI * 2;
    balls.push(circle(cx + Math.cos(a) * 9, cy + Math.sin(a) * 9, 4.2));
  }
  paint(img, union(...balls), plain('green', { bias: 0.05 }));
  for (let i = 0; i < 6; i += 1) {
    const a = (i / 6) * Math.PI * 2 + 0.4;
    img.rect(Math.round(cx + Math.cos(a) * 9), Math.round(cy + Math.sin(a) * 9), 2, 2, PAL.glove[3]);
  }
  paint(img, union(ellipse(cx - 4, cy + 10, 4.6, 3, 0.4), ellipse(cx + 4, cy + 10, 4.6, 3, -0.4), circle(cx, cy + 10, 2.2)), plain('glove', { bias: 0.1 }));
}

export function paintWall() {
  const { w, h } = SCENE;
  const img = new Img(w, h);
  const lights = [];
  // Planks, lit warm in the middle and dark under the rafters.
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      const plank = Math.floor(x / 15);
      const edge = x % 15 === 0;
      const warm = 1 - Math.abs(y - 110) / 150 - Math.abs(x - 240) / 700;
      let t = warm + ((plank * 37) % 5) * 0.04 + (dith(x, y) - 0.5) * 0.22;
      if ((x * 7 + plank * 13) % 15 === 4 && (y + plank * 9) % 23 < 9) t -= 0.12;
      const idx = edge ? 0 : t < 0.42 ? 0 : t < 0.68 ? 1 : t < 0.93 ? 2 : 3;
      img.set(x, y, PAL.wood[idx]);
    }
  }
  // Rafters and posts.
  const beam = (x, y, bw, bh) => {
    img.rect(x, y, bw, bh, PAL.wood[0]);
    img.rect(x + 1, y + 1, bw - 2, 1, PAL.wood[2]);
    img.rect(x, y + bh, bw, 1, C.out);
  };
  beam(0, 60, w, 5);
  for (const bx of [156, 318]) {
    img.rect(bx, 0, 7, 190, PAL.wood[1]);
    img.rect(bx, 0, 1, 190, PAL.wood[3]);
    img.rect(bx + 6, 0, 1, 190, C.out);
  }
  // Windows.
  const windows = [window(img, 92, 70, 128, 30), window(img, 240, 72, 134, 34), window(img, 388, 70, 128, 30)];
  // Shelves with toys on the left, a conveyor and a gear on the right.
  beam(4, 104, 46, 3);
  paint(img, union(circle(18, 92, 7), circle(18, 82, 5.5), circle(13, 78, 2.4), circle(23, 78, 2.4), circle(11, 95, 3), circle(25, 95, 3)), plain('woodLight', { bias: 0.1 }));
  stamp(img, 16, 81, ['K.K', '...', '.K.'], { K: C.ink });
  gift(img, 31, 92, 12, 12, 'green', 'gold');
  beam(4, 136, 46, 3);
  gift(img, 8, 124, 14, 12, 'glove', 'gold');
  gift(img, 26, 120, 16, 16, 'blue', 'fluff');
  const gear = [];
  for (let i = 0; i < 10; i += 1) {
    const a = (i / 10) * Math.PI * 2;
    gear.push(circle(452 + Math.cos(a) * 15, 88 + Math.sin(a) * 15, 3.4));
  }
  paint(img, union(circle(452, 88, 14), ...gear), plain('brass', { bias: -0.05 }));
  paint(img, circle(452, 88, 6), plain('wood', { bias: -0.2 }));
  paint(img, circle(430, 104, 8), plain('brass', { bias: -0.1 }));
  paint(img, circle(430, 104, 3), plain('wood', { bias: -0.2 }));
  paint(img, capsule(424, 124, 480, 124, 4), plain('black', { bias: 0.2 }));
  for (let x = 426; x < 480; x += 6) img.rect(x, 123, 2, 3, PAL.black[3]);
  gift(img, 432, 107, 13, 12, 'glove', 'green');
  gift(img, 452, 104, 15, 15, 'gold', 'glove');
  gift(img, 470, 108, 12, 11, 'green', 'fluff');
  // Wreaths on the posts.
  wreath(img, 159, 96);
  wreath(img, 321, 96);
  // Lanterns.
  for (const lx of [66, 414]) {
    img.rect(lx, 0, 1, 34, C.out);
    paint(img, poly([[lx - 5, 34], [lx + 6, 34], [lx + 6, 48], [lx - 5, 48]], 0.5), plain('gold', { bias: 0.35 }));
    img.rect(lx - 6, 32, 13, 2, PAL.black[1]);
    img.rect(lx - 6, 48, 13, 2, PAL.black[1]);
    img.rect(lx, 34, 1, 14, PAL.black[1]);
  }
  // The knitted banner.
  knitRect(img, 118, 6, 244, 30, (x, y) => {
    if (y < 2 || y >= 28) return Math.floor(x / 2) % 2 === 0 ? 'cream' : 'green';
    if (x < 2 || x >= 242) return 'cream';
    return 'red';
  });
  img.rect(117, 5, 246, 1, C.out);
  img.rect(117, 36, 246, 1, C.out);
  img.rect(117, 5, 1, 32, C.out);
  img.rect(362, 5, 1, 32, C.out);
  const title = 'THUNDERDOME';
  text(img, title, 240 - Math.floor(textWidth(title, 2) / 2), 14, 2, PAL.cream[3], C.out);
  for (let j = 0; j < DEER.length; j += 1) {
    for (let i = 0; i < DEER[j].length; i += 1) {
      if (DEER[j][i] !== '#') continue;
      img.set(132 + i, 16 + j, PAL.gold[2]);
      img.set(347 - i, 16 + j, PAL.gold[2]);
    }
  }
  knitRect(img, 146, 40, 188, 13, (x, y) => (y === 0 || y === 12 ? 'green' : 'cream'));
  img.rect(145, 39, 190, 1, C.out);
  img.rect(145, 53, 190, 1, C.out);
  img.rect(145, 39, 1, 15, C.out);
  img.rect(334, 39, 1, 15, C.out);
  const sub = 'UGLY SWEATER SHOWDOWN';
  text(img, sub, 240 - Math.floor(textWidth(sub, 1) / 2), 43, 1, PAL.green[1], null);
  for (const sx of [152, 322]) stamp(img, sx, 43, SNOWFLAKE, { '#': PAL.glove[1] });
  // Garland along the rafters, and strings of lights.
  paint(img, fluff(0, 2, w, 2, 5.4, 48, 1.2), plain('green', { bias: -0.05 }));
  for (let i = 0; i < 40; i += 1) img.rect(6 + i * 12, 4 + (i % 3), 2, 2, PAL.glove[i % 2 === 0 ? 2 : 3]);
  const string = (x0, x1, y0, sag) => {
    const n = Math.round((x1 - x0) / 13);
    for (let x = x0; x <= x1; x += 1) {
      const t = (x - x0) / (x1 - x0);
      img.set(x, Math.round(y0 + Math.sin(t * Math.PI) * sag), C.out);
    }
    for (let i = 1; i < n; i += 1) {
      const t = i / n;
      const bx = Math.round(x0 + (x1 - x0) * t);
      const by = Math.round(y0 + Math.sin(t * Math.PI) * sag) + 1;
      lights.push([bx, by, lights.length % 4]);
      img.rect(bx - 1, by, 3, 3, PAL.gold[1]);
    }
  };
  string(0, 116, 9, 12);
  string(364, 479, 9, 12);
  string(8, 150, 62, 6);
  string(330, 472, 62, 6);
  // The championship sweater hangs over the ring, waiting for a winner.
  img.rect(240, 54, 1, 6, C.out);
  img.blit(paintChampionSweater(1), 208, 57);
  // A big tree in the corner, and a heap of presents.
  pineTree(img, 28, 190, 74, 54, false);
  stamp(img, 24, 110, ['..s..', '.sss.', 'sssss', '.sss.', 's...s'], { s: C.star });
  for (const [ox, oy, col] of [[20, 138, 'glove'], [34, 150, 'gold'], [16, 162, 'blue'], [40, 170, 'glove'], [26, 176, 'gold']]) {
    paint(img, circle(ox, oy, 2.6), plain(col, { bias: 0.2 }));
  }
  gift(img, 440, 168, 18, 16, 'blue', 'gold');
  gift(img, 458, 160, 20, 24, 'glove', 'green');
  gift(img, 428, 174, 12, 10, 'green', 'gold');
  // Bleachers behind the ropes.
  for (let y = 150; y < 200; y += 1) {
    for (let x = 0; x < w; x += 1) {
      if (img.get(x, y)[0] === PAL.wood[0][0] || true) {
        const row = Math.floor((y - 150) / 12);
        const t = 0.35 + row * 0.06 + (dith(x, y) - 0.5) * 0.2;
        if (x > 54 && x < 426) img.set(x, y, (y - 150) % 12 === 0 ? C.out : PAL.wood[t < 0.42 ? 0 : 1]);
      }
    }
  }
  return { img, lights, windows };
}

export function paintRing() {
  const { w, h } = SCENE;
  const img = new Img(w, h);
  // Canvas floor, in gentle perspective.
  const top = 190;
  const bottom = 248;
  for (let y = top; y < bottom; y += 1) {
    const t = (y - top) / (bottom - top);
    const inset = Math.round(26 * (1 - t));
    for (let x = inset; x < w - inset; x += 1) {
      const edge = x < inset + 3 || x >= w - inset - 3 || y < top + 2;
      const k = knit(x, y);
      const shade = t + (dith(x, y) - 0.5) * 0.25;
      const r = edge ? PAL.red : PAL.cream;
      img.set(x, y, edge ? r[2] : k > 0 ? r[3] : shade < 0.25 ? r[1] : r[2]);
    }
    img.set(inset - 1, y, C.out);
    img.set(w - inset, y, C.out);
  }
  img.rect(26, top - 1, w - 52, 1, C.out);
  // A big red snowflake in the middle of the mat, squashed by the perspective.
  for (let j = 0; j < 7; j += 1) {
    for (let i = 0; i < 7; i += 1) {
      if (SNOWFLAKE[j][i] !== '#') continue;
      for (let yy = 0; yy < 5; yy += 1) {
        for (let xx = 0; xx < 12; xx += 1) {
          const x = 240 - 42 + i * 12 + xx;
          const y = 201 + j * 5 + yy;
          img.set(x, y, knit(x, y) > 0 ? PAL.glove[3] : PAL.glove[1]);
        }
      }
    }
  }
  // Knitted apron along the front.
  knitRect(img, 0, bottom, w, h - bottom, (x, y) => {
    if (y < 2) return 'cream';
    if (y < 4) return Math.floor(x / 2) % 2 === 0 ? 'green' : 'cream';
    if (y >= 6 && y < 13) return motif(SNOWFLAKE, x % 12, y - 6) === '#' ? 'cream' : 'red';
    if (y >= 14 && y < 22) {
      const m = motif(TREE, (x + 6) % 12, y - 14);
      return m === '#' ? 'green' : m === 'o' ? 'gold' : 'red';
    }
    return 'red';
  });
  img.rect(0, bottom - 1, w, 1, C.out);
  // Candy cane ropes.
  const cane = (x, y, hit) => tone(hit, x, y, PAL[Math.floor((x + y * 2) / 5) % 2 === 0 ? 'glove' : 'white'], { bias: 0.15 });
  for (const ry of [146, 160, 174]) paint(img, capsule(34, ry, 446, ry, 2.5), cane);
  // Corner posts with bows.
  for (const px of [34, 446]) {
    paint(img, union(capsule(px, 136, px, 198, 7.5), circle(px, 131, 8.5)), plain('brass', { bias: 0.1 }));
    img.rect(px - 7, 142, 15, 2, PAL.brass[0]);
    img.rect(px - 7, 190, 15, 2, PAL.brass[0]);
    paint(img, union(ellipse(px - 9, 160, 9, 6, 0.45), ellipse(px + 9, 160, 9, 6, -0.45)), plain('glove', { bias: 0.05 }));
    paint(img, union(capsule(px - 3, 164, px - 8, 178, 3, 2.2), capsule(px + 3, 164, px + 8, 178, 3, 2.2)), plain('glove', { bias: -0.1 }));
    paint(img, circle(px, 161, 4), plain('glove', { bias: 0.2 }));
  }
  return img;
}

export const ELF_CELL = { w: 34, h: 44, ax: 17, ay: 42 };

export function paintElves() {
  const sheet = new Img(ELF_CELL.w * 4, ELF_CELL.h);
  [['green', 'glove'], ['glove', 'green']].forEach(([main, trim], v) => {
    for (let frame = 0; frame < 2; frame += 1) {
      const img = new Img(ELF_CELL.w, ELF_CELL.h);
      const cx = ELF_CELL.ax;
      const by = ELF_CELL.ay - (frame === 1 ? 2 : 0);
      const armY = frame === 1 ? by - 30 : by - 12;
      const armX = frame === 1 ? 12 : 10;
      for (const side of [-1, 1]) {
        paint(img, capsule(cx + side * 6, by - 15, cx + side * armX, armY, 3, 2.6), plain(main, { bias: 0.1 }));
        paint(img, circle(cx + side * armX, armY - 1, 2.8), plain('skin', { bias: 0.2 }));
      }
      paint(img, ellipse(cx, by - 9, 8, 9.5), plain(main, { bias: 0.1 }));
      paint(img, capsule(cx - 6, by - 17, cx + 6, by - 17, 2.6), plain(trim, { bias: 0.15 }));
      for (const side of [-1, 1]) paint(img, ellipse(cx + side * 9.5, by - 24, 4.5, 2.4, side * -0.5), plain('skin', { bias: 0.1 }));
      paint(img, circle(cx, by - 24, 7.5), plain('skin', { bias: 0.15 }));
      paint(img, poly([[cx - 8, by - 28], [cx + 8, by - 28], [cx + 3, by - 40]], 0.8), plain(main, { bias: 0.15 }));
      paint(img, capsule(cx - 7, by - 28, cx + 7, by - 28, 2.2), plain(trim, { bias: 0.2 }));
      paint(img, circle(cx + 4, by - 40, 2.4), plain('gold', { bias: 0.3 }));
      stamp(img, cx - 4, by - 26, ['K....K', 'K....K'], { K: C.ink });
      stamp(img, cx - 3, by - 22, frame === 1 ? ['KKKKKK', 'KRRRRK', '.KKKK.'] : ['K....K', '.KKKK.'], { K: C.ink, R: C.tongue });
      stamp(img, cx - 7, by - 23, ['b'], { b: C.blush });
      stamp(img, cx + 6, by - 23, ['b'], { b: C.blush });
      const done = new Img(ELF_CELL.w, ELF_CELL.h);
      done.blit(img, 0, 0);
      sheet.blit(done, (v * 2 + frame) * ELF_CELL.w, 0);
    }
  });
  return sheet;
}

export const FX_CELL = 32;
export const FX_NAMES = ['burst0', 'burst1', 'burst2', 'star', 'question', 'bang', 'check', 'cross', 'ding', 'sweat'];

export function paintFx() {
  const sheet = new Img(FX_CELL * FX_NAMES.length, FX_CELL);
  const cell = (i) => {
    const img = new Img(FX_CELL, FX_CELL);
    return [img, () => sheet.blit(img, i * FX_CELL, 0)];
  };
  const starPoly = (cx, cy, r1, r2, n) => {
    const pts = [];
    for (let i = 0; i < n * 2; i += 1) {
      const a = (i / (n * 2)) * Math.PI * 2 - Math.PI / 2;
      const r = i % 2 === 0 ? r1 : r2;
      pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
    }
    return poly(pts, 0.4);
  };
  const flatC = (c) => () => c;
  [[9, 4], [13, 6], [15, 5]].forEach(([r1, r2], i) => {
    const [img, done] = cell(i);
    paint(img, starPoly(16, 16, r1, r2, 8), flatC(C.star), { outline: hex('#b4491c') });
    paint(img, starPoly(16, 16, r1 * 0.55, r2 * 0.6, 8), flatC(C.white), { outline: null });
    done();
  });
  {
    const [img, done] = cell(3);
    paint(img, starPoly(16, 16, 7, 3, 5), flatC(C.star), { outline: hex('#b4491c') });
    done();
  }
  const glyphs = {
    4: ['.WWWW.', 'WW..WW', '....WW', '...WW.', '..WW..', '..WW..', '......', '..WW..', '..WW..'],
    5: ['.WW.', '.WW.', '.WW.', '.WW.', '.WW.', '.WW.', '....', '.WW.', '.WW.'],
  };
  for (const [i, rows] of Object.entries(glyphs)) {
    const [img, done] = cell(Number(i));
    const big = new Img(FX_CELL, FX_CELL);
    rows.forEach((row, j) => [...row].forEach((ch, k) => ch === 'W' && big.rect(8 + k * 2, 6 + j * 2, 2, 2, C.white)));
    for (let y = 0; y < FX_CELL; y += 1) {
      for (let x = 0; x < FX_CELL; x += 1) {
        if (big.alpha(x, y)) continue;
        if (big.alpha(x - 1, y) || big.alpha(x + 1, y) || big.alpha(x, y - 1) || big.alpha(x, y + 1)) img.set(x, y, C.out);
      }
    }
    img.blit(big, 0, 0);
    done();
  }
  {
    const [img, done] = cell(6);
    paint(img, union(capsule(8, 17, 13, 23, 2.6), capsule(13, 23, 24, 9, 2.6)), flatC(PAL.green[3]), { outline: C.out });
    done();
  }
  {
    const [img, done] = cell(7);
    paint(img, union(capsule(9, 9, 23, 23, 2.6), capsule(23, 9, 9, 23, 2.6)), flatC(PAL.glove[2]), { outline: C.out });
    done();
  }
  {
    const [img, done] = cell(8);
    paint(img, union(capsule(6, 10, 2, 6, 1.4), capsule(8, 16, 2, 16, 1.4), capsule(6, 22, 2, 26, 1.4), capsule(26, 10, 30, 6, 1.4), capsule(24, 16, 30, 16, 1.4), capsule(26, 22, 30, 26, 1.4)), flatC(C.star), { outline: hex('#b4491c') });
    done();
  }
  {
    const [img, done] = cell(9);
    paint(img, union(circle(16, 19, 4.5), poly([[16, 8], [20, 18], [12, 18]], 0.3)), flatC(hex('#9ad8ff')), { outline: C.outBlue });
    img.rect(14, 18, 2, 2, C.white);
    done();
  }
  return sheet;
}

export function paintBelt() {
  const img = new Img(120, 56);
  paint(img, capsule(10, 28, 110, 28, 11), plain('red', { bias: -0.05 }));
  for (let x = 6; x < 114; x += 6) img.rect(x, 27, 2, 2, PAL.gold[2]);
  paint(img, union(ellipse(28, 28, 12, 13), ellipse(92, 28, 12, 13)), plain('gold', { bias: 0.05 }));
  stamp(img, 25, 25, SNOWFLAKE, { '#': PAL.green[1] });
  stamp(img, 89, 25, SNOWFLAKE, { '#': PAL.green[1] });
  paint(img, ellipse(60, 28, 22, 24), plain('gold', { bias: 0.1 }));
  paint(img, ellipse(60, 28, 16, 18), plain('green', { bias: 0.1 }));
  for (let j = 0; j < DEER.length; j += 1) {
    for (let i = 0; i < DEER[j].length; i += 1) if (DEER[j][i] === '#') img.set(53 + i, 23 + j, PAL.gold[3]);
  }
  paint(img, poly([[60, 4], [62, 9], [67, 9], [63, 12], [65, 17], [60, 14], [55, 17], [57, 12], [53, 9], [58, 9]], 0.3), () => C.star, { outline: hex('#b4491c') });
  return img;
}

export function paintTrophy() {
  const img = new Img(64, 88);
  paint(img, poly([[10, 76], [54, 76], [58, 86], [6, 86]], 0.5), plain('black', { bias: 0.2 }));
  paint(img, poly([[18, 44], [46, 44], [46, 76], [18, 76]], 0.6), (x, y, hit) =>
    tone(hit, x, y, PAL[x < 22 || x > 41 ? 'gold' : 'green'], { bias: (x + y) % 9 < 3 ? 0.35 : 0.05 }),
  );
  paint(img, capsule(14, 43, 50, 43, 3), plain('gold', { bias: 0.1 }));
  for (const side of [-1, 1]) {
    paint(img, ellipse(32 + side * 16, 22, 7, 9), plain('gold', { bias: 0 }));
    paint(img, ellipse(32 + side * 16, 22, 3.4, 5.4), () => null, { outline: null });
  }
  paint(img, union(ellipse(32, 20, 15, 14), poly([[26, 30], [38, 30], [36, 40], [28, 40]], 0.4)), plain('gold', { bias: 0.12 }));
  paint(img, ellipse(32, 9, 15, 4), plain('gold', { bias: -0.2 }));
  stamp(img, 29, 17, SNOWFLAKE, { '#': PAL.glove[1] });
  return img;
}

// ---- small tiles for the pages around the arena ------------------------------------------

function solidKnit(w, h, dark, mid, light) {
  const img = new Img(w, h);
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      const k = knit(x, y);
      img.set(x, y, k > 0 ? light : k < 0 ? dark : mid);
    }
  }
  return img;
}

export function paintTiles() {
  const band = new Img(48, 16);
  knitRect(band, 0, 0, 48, 16, (x, y) => {
    if (y === 0 || y === 15) return 'green';
    if (y === 1 || y === 14) return Math.floor(x / 2) % 2 === 0 ? 'cream' : 'red';
    if (y >= 4 && y < 12) {
      const cell = Math.floor(x / 12) % 2;
      if (cell === 0) return motif(SNOWFLAKE, (x % 12) - 2, y - 4) === '#' ? 'cream' : 'red';
      const m = motif(TREE, (x % 12) - 2, y - 4);
      return m === '#' ? 'green' : m === 'o' ? 'gold' : 'red';
    }
    return 'red';
  });
  const lights = (lit) => {
    const img = new Img(96, 18);
    const colors = ['glove', 'gold', 'green', 'blueGlove'];
    for (let x = 0; x < 96; x += 1) {
      img.set(x, Math.round(2 + Math.sin(((x % 48) / 48) * Math.PI) * 5), hex('#0a140f'));
    }
    for (let i = 0; i < 6; i += 1) {
      const bx = 8 + i * 16;
      const by = Math.round(2 + Math.sin(((bx % 48) / 48) * Math.PI) * 5) + 5;
      const on = lit ? i % 2 === 0 : i % 2 === 1;
      paint(img, ellipse(bx + 0.5, by, 3, 4), plain(colors[i % 4], { bias: on ? 0.45 : -0.35 }), { outline: hex('#0a140f') });
      if (on) img.rect(bx, by - 2, 1, 2, C.white);
    }
    return img;
  };
  return {
    'tile-green': solidKnit(8, 8, hex('#0b1610'), hex('#101e16'), hex('#17291f')),
    'tile-red': solidKnit(8, 8, hex('#a3192d'), hex('#b91f35'), hex('#c62a40')),
    'tile-blue': solidKnit(8, 8, hex('#11406f'), hex('#174e85'), hex('#1e5a96')),
    'tile-pine': solidKnit(8, 8, hex('#0e3122'), hex('#123c29'), hex('#184a33')),
    'tile-purple': solidKnit(8, 8, hex('#4a2590'), hex('#5a2ea6'), hex('#6a3cba')),
    band,
    'lights-a': lights(true),
    'lights-b': lights(false),
  };
}

/**
 * The Ugly Sweater Championship sweater on its hanger. `k` scales it: 1 for the wall of the
 * arena, 2 for the pages. It is our own design, made to be as loud as possible.
 */
export function paintChampionSweater(k = 1) {
  const img = new Img(64 * k, 58 * k);
  const cx = 32 * k;
  const mat = (x, y, hit) => {
    const name = championKnit((x - cx) / k, (y - 30 * k) / k);
    return tone(hit, x, y, PAL[name], { knitAmt: 0.18, dither: 0.1, bias: 0.12 });
  };
  const sleeve = (x, y, hit) => {
    const band = Math.floor(hit.u / k) % 8;
    const name = band < 2 ? 'gold' : band < 4 ? 'pink' : band === 5 ? 'green' : 'purple';
    return tone(hit, x, y, PAL[name], { knitAmt: 0.18, bias: 0.1 });
  };
  // Hanger.
  paint(img, capsule(cx, 2 * k, cx, 7 * k, 1.2 * k), plain('brass'));
  for (const side of [-1, 1]) {
    paint(img, capsule(cx + side * 14 * k, 13 * k, cx + side * 27 * k, 36 * k, 6.5 * k, 5.5 * k), sleeve);
    // Candy cane cuffs.
    paint(img, capsule(cx + side * 26 * k, 37 * k, cx + side * 29 * k, 42 * k, 5.6 * k), (x, y, hit) =>
      tone(hit, x, y, PAL[Math.floor((x + y) / (2 * k)) % 2 === 0 ? 'glove' : 'fluff'], { bias: 0.15 }),
    );
  }
  paint(img, poly([[cx - 17 * k, 10 * k], [cx + 17 * k, 10 * k], [cx + 19 * k, 46 * k], [cx - 19 * k, 46 * k]], 0.7), mat);
  // A pocket with two boots kicking out of it.
  for (const side of [-1, 1]) {
    paint(img, capsule(cx + side * 3 * k, 33 * k, cx + side * 6 * k, 24 * k, 2 * k), plain('red', { bias: 0.1 }));
    paint(img, union(circle(cx + side * 6.5 * k, 22 * k, 2.6 * k), circle(cx + side * 9 * k, 21.5 * k, 2 * k)), plain('black', { bias: 0.2 }));
    paint(img, circle(cx + side * 5.6 * k, 25.5 * k, 2.2 * k), plain('fluff'));
  }
  paint(img, poly([[cx - 9 * k, 32 * k], [cx + 9 * k, 32 * k], [cx + 8 * k, 41 * k], [cx - 8 * k, 41 * k]], 0.6), plain('green', { bias: 0.15 }));
  // Tinsel collar and hem.
  const tinsel = ['gold', 'green', 'pink', 'gold', 'green', 'pink', 'gold'];
  tinsel.forEach((name, i) => {
    paint(img, circle(cx + (i - 3) * 4.2 * k, 9 * k + (i % 2) * k, 3.2 * k), plain(name, { bias: 0.25 }));
  });
  paint(img, capsule(cx - 19 * k, 46 * k, cx + 19 * k, 46 * k, 2.4 * k), (x, y, hit) =>
    tone(hit, x, y, PAL[Math.floor(x / (2 * k)) % 2 === 0 ? 'gold' : 'pink'], { bias: 0.1 }),
  );
  // Oversized baubles dangling from the hem.
  [['glove', -13], ['gold', -4], ['green', 5], ['blueGlove', 14]].forEach(([name, dx], i) => {
    const by = (51 + (i % 2) * 2) * k;
    img.rect(Math.round(cx + dx * k), 48 * k, Math.max(1, k - 1) || 1, by - 48 * k - 2 * k, C.out);
    paint(img, circle(cx + dx * k + 0.5, by, 3.6 * k), plain(name, { bias: 0.25 }));
  });
  return img;
}
