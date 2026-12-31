// A tiny software rasteriser for chunky pixel art.
// Shapes return a surface hit (how deep inside, and a fake normal), materials turn a hit into
// one colour of a short ramp, and every part gets a dark outline before it is laid down.
import fs from 'node:fs';
import zlib from 'node:zlib';

export const hex = (h) => {
  const n = parseInt(h.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};

export const ramp = (...colors) => colors.map(hex);

export class Img {
  constructor(w, h) {
    this.w = w;
    this.h = h;
    this.d = new Uint8ClampedArray(w * h * 4);
  }

  set(x, y, c, a = 255) {
    x |= 0;
    y |= 0;
    if (x < 0 || y < 0 || x >= this.w || y >= this.h) return;
    const i = (y * this.w + x) * 4;
    this.d[i] = c[0];
    this.d[i + 1] = c[1];
    this.d[i + 2] = c[2];
    this.d[i + 3] = a;
  }

  alpha(x, y) {
    if (x < 0 || y < 0 || x >= this.w || y >= this.h) return 0;
    return this.d[(y * this.w + x) * 4 + 3];
  }

  get(x, y) {
    const i = (y * this.w + x) * 4;
    return [this.d[i], this.d[i + 1], this.d[i + 2]];
  }

  rect(x, y, w, h, c) {
    for (let j = 0; j < h; j += 1) for (let i = 0; i < w; i += 1) this.set(x + i, y + j, c);
  }

  /** Copies every opaque pixel of `src`. */
  blit(src, dx, dy, { flip = false } = {}) {
    for (let y = 0; y < src.h; y += 1) {
      for (let x = 0; x < src.w; x += 1) {
        const sx = flip ? src.w - 1 - x : x;
        const i = (y * src.w + sx) * 4;
        if (src.d[i + 3] === 0) continue;
        this.set(dx + x, dy + y, [src.d[i], src.d[i + 1], src.d[i + 2]], src.d[i + 3]);
      }
    }
  }

  flipX() {
    const out = new Img(this.w, this.h);
    out.blit(this, 0, 0, { flip: true });
    return out;
  }

  scale(k) {
    const out = new Img(this.w * k, this.h * k);
    for (let y = 0; y < out.h; y += 1) {
      for (let x = 0; x < out.w; x += 1) {
        const i = (((y / k) | 0) * this.w + ((x / k) | 0)) * 4;
        const o = (y * out.w + x) * 4;
        out.d[o] = this.d[i];
        out.d[o + 1] = this.d[i + 1];
        out.d[o + 2] = this.d[i + 2];
        out.d[o + 3] = this.d[i + 3];
      }
    }
    return out;
  }

  /** Flattens onto a solid colour, for contact sheets. */
  onto(c) {
    const out = new Img(this.w, this.h);
    out.rect(0, 0, this.w, this.h, c);
    out.blit(this, 0, 0);
    return out;
  }
}

// ---- light -------------------------------------------------------------------------------

export const light = { x: -0.46, y: -0.66, z: 0.6 };

/** Characters that face left are painted facing right under a mirrored light, then flipped. */
export function mirrorLight(on) {
  light.x = on ? 0.46 : -0.46;
}

const B4 = [
  [0, 8, 2, 10],
  [12, 4, 14, 6],
  [3, 11, 1, 9],
  [15, 7, 13, 5],
];

export function lum(hit) {
  const nz = Math.sqrt(Math.max(0, 1 - hit.nx * hit.nx - hit.ny * hit.ny));
  return hit.nx * light.x + hit.ny * light.y + nz * light.z;
}

/** Staggered stitches: one bright and one dark pixel in every 4 by 2 block. */
export function knit(x, y) {
  const k = (x + 2 * (y & 1)) & 3;
  return k === 0 ? 1 : k === 2 ? -1 : 0;
}

/** Picks one of the four tones of a ramp: shadow, mid, light, highlight. */
export function tone(hit, x, y, r, { dither = 0.1, bias = 0, knitAmt = 0, cuts = [0.02, 0.44, 0.86] } = {}) {
  let i = lum(hit) + bias;
  i += ((B4[y & 3][x & 3] + 0.5) / 16 - 0.5) * dither;
  if (knitAmt) i += knit(x, y) * knitAmt;
  const idx = i < cuts[0] ? 0 : i < cuts[1] ? 1 : i < cuts[2] ? 2 : 3;
  return r[Math.min(idx, r.length - 1)];
}

export const flat = (r, opts) => (x, y, hit) => tone(hit, x, y, r, opts);

// ---- shapes ------------------------------------------------------------------------------

export function ellipse(cx, cy, rx, ry, rot = 0) {
  const c = Math.cos(rot);
  const s = Math.sin(rot);
  const fn = (x, y) => {
    const dx = x - cx;
    const dy = y - cy;
    const lx = (dx * c + dy * s) / rx;
    const ly = (-dx * s + dy * c) / ry;
    const d = Math.hypot(lx, ly);
    if (d > 1) return null;
    return { d, nx: lx * c - ly * s, ny: lx * s + ly * c, u: lx * rx, v: ly * ry };
  };
  const r = Math.max(rx, ry) + 1;
  fn.bb = [cx - r, cy - r, cx + r, cy + r];
  return fn;
}

export const circle = (cx, cy, r) => ellipse(cx, cy, r, r);

/** A limb: a line with a radius at each end. `u` runs along it, `v` across. */
export function capsule(x1, y1, x2, y2, r1, r2 = r1) {
  const vx = x2 - x1;
  const vy = y2 - y1;
  const len2 = vx * vx + vy * vy || 1e-6;
  const len = Math.sqrt(len2);
  const fn = (x, y) => {
    let t = ((x - x1) * vx + (y - y1) * vy) / len2;
    t = Math.max(0, Math.min(1, t));
    const r = r1 + (r2 - r1) * t;
    const dx = x - (x1 + vx * t);
    const dy = y - (y1 + vy * t);
    const dist = Math.hypot(dx, dy);
    if (dist > r) return null;
    return { d: dist / r, nx: dx / r, ny: dy / r, u: t * len, v: (dy * vx - dx * vy) / len, t };
  };
  const r = Math.max(r1, r2) + 1;
  fn.bb = [Math.min(x1, x2) - r, Math.min(y1, y2) - r, Math.max(x1, x2) + r, Math.max(y1, y2) + r];
  return fn;
}

/** A filled convex or concave polygon, shaded as a gentle pillow. */
export function poly(points, bulge = 0.5) {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const [px, py] of points) {
    x0 = Math.min(x0, px);
    y0 = Math.min(y0, py);
    x1 = Math.max(x1, px);
    y1 = Math.max(y1, py);
  }
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  const fn = (x, y) => {
    let inside = false;
    for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
      const [xi, yi] = points[i];
      const [xj, yj] = points[j];
      if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
    }
    if (!inside) return null;
    const nx = ((x - cx) / ((x1 - x0) / 2 || 1)) * bulge;
    const ny = ((y - cy) / ((y1 - y0) / 2 || 1)) * bulge;
    return { d: Math.min(1, Math.hypot(nx, ny)), nx, ny, u: x - cx, v: y - cy };
  };
  fn.bb = [x0 - 1, y0 - 1, x1 + 1, y1 + 1];
  return fn;
}

/** The union takes the hit that is deepest inside, which gives fluffy scalloped shading. */
export function union(...shapes) {
  const fn = (x, y) => {
    let best = null;
    for (const s of shapes) {
      const h = s(x, y);
      if (h && (!best || h.d < best.d)) best = h;
    }
    return best;
  };
  fn.bb = shapes.reduce(
    (b, s) => [Math.min(b[0], s.bb[0]), Math.min(b[1], s.bb[1]), Math.max(b[2], s.bb[2]), Math.max(b[3], s.bb[3])],
    [Infinity, Infinity, -Infinity, -Infinity],
  );
  return fn;
}

/** Keeps the part of `shape` where `keep(x, y)` is true. */
export function clip(shape, keep) {
  const fn = (x, y) => (keep(x, y) ? shape(x, y) : null);
  fn.bb = shape.bb;
  return fn;
}

/** A row of soft balls between two points: fur trim, cuffs, hat bands. */
export function fluff(x1, y1, x2, y2, r, count, wobble = 0.8) {
  const balls = [];
  for (let i = 0; i < count; i += 1) {
    const t = count === 1 ? 0.5 : i / (count - 1);
    const w = i % 2 === 0 ? wobble : -wobble;
    balls.push(circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t + w, r + (i % 2 === 0 ? 0.4 : -0.3)));
  }
  return union(...balls);
}

// ---- painting ----------------------------------------------------------------------------

export const OUTLINE = hex('#1d0d14');

/**
 * Lays a shaded part onto the image with a one pixel outline around it.
 * `mat(x, y, hit)` returns a colour, or null to leave a hole.
 */
export function paint(img, shape, mat, { outline = OUTLINE, thick = false } = {}) {
  const x0 = Math.max(0, Math.floor(shape.bb[0]) - 1);
  const y0 = Math.max(0, Math.floor(shape.bb[1]) - 1);
  const x1 = Math.min(img.w - 1, Math.ceil(shape.bb[2]) + 1);
  const y1 = Math.min(img.h - 1, Math.ceil(shape.bb[3]) + 1);
  if (x1 < x0 || y1 < y0) return;
  const bw = x1 - x0 + 1;
  const bh = y1 - y0 + 1;
  const cols = new Array(bw * bh).fill(null);
  for (let y = y0; y <= y1; y += 1) {
    for (let x = x0; x <= x1; x += 1) {
      const hit = shape(x + 0.5, y + 0.5);
      if (!hit) continue;
      const c = mat(x, y, hit);
      if (c) cols[(y - y0) * bw + (x - x0)] = c;
    }
  }
  const has = (x, y) => x >= 0 && y >= 0 && x < bw && y < bh && cols[y * bw + x] !== null;
  if (outline) {
    for (let y = 0; y < bh; y += 1) {
      for (let x = 0; x < bw; x += 1) {
        if (cols[y * bw + x] !== null) continue;
        const near =
          has(x - 1, y) || has(x + 1, y) || has(x, y - 1) || has(x, y + 1) ||
          (thick && (has(x - 1, y - 1) || has(x + 1, y - 1) || has(x - 1, y + 1) || has(x + 1, y + 1)));
        if (near) img.set(x + x0, y + y0, outline);
      }
    }
  }
  for (let y = 0; y < bh; y += 1) {
    for (let x = 0; x < bw; x += 1) {
      const c = cols[y * bw + x];
      if (c) img.set(x + x0, y + y0, c);
    }
  }
}

/** Adds one more dark pixel around everything drawn so far, for a heavy silhouette. */
export function silhouette(img, color = OUTLINE) {
  const marks = [];
  for (let y = 0; y < img.h; y += 1) {
    for (let x = 0; x < img.w; x += 1) {
      if (img.alpha(x, y)) continue;
      if (img.alpha(x - 1, y) || img.alpha(x + 1, y) || img.alpha(x, y - 1) || img.alpha(x, y + 1)) {
        marks.push(x, y);
      }
    }
  }
  for (let i = 0; i < marks.length; i += 2) img.set(marks[i], marks[i + 1], color);
}

/**
 * Stamps hand-placed pixels. `rows` are strings, `legend` maps a character to a colour.
 * A space or dot is left alone.
 */
export function stamp(img, x, y, rows, legend, { flip = false } = {}) {
  for (let j = 0; j < rows.length; j += 1) {
    const row = rows[j];
    for (let i = 0; i < row.length; i += 1) {
      const ch = row[flip ? row.length - 1 - i : i];
      const c = legend[ch];
      if (c) img.set(Math.round(x) + i, Math.round(y) + j, c);
    }
  }
}

/** Looks up one cell of a repeated knit motif. Returns the character, or '.'. */
export function motif(rows, u, v) {
  const row = rows[Math.floor(v)];
  if (!row) return '.';
  return row[Math.floor(u)] ?? '.';
}

// ---- two bone limbs ----------------------------------------------------------------------

/** Where the elbow or knee goes. `bend` is 1 or -1 and picks the side. */
export function bend2(sx, sy, tx, ty, l1, l2, bend) {
  let dx = tx - sx;
  let dy = ty - sy;
  let d = Math.hypot(dx, dy) || 1e-6;
  const max = l1 + l2 - 0.05;
  const min = Math.abs(l1 - l2) + 0.05;
  const clamped = Math.max(min, Math.min(max, d));
  dx *= clamped / d;
  dy *= clamped / d;
  d = clamped;
  const a = Math.atan2(dy, dx);
  const cosA = Math.max(-1, Math.min(1, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)));
  const ang = Math.acos(cosA) * bend;
  return { jx: sx + Math.cos(a + ang) * l1, jy: sy + Math.sin(a + ang) * l1, ex: sx + dx, ey: sy + dy };
}

// ---- PNG ---------------------------------------------------------------------------------

const CRC = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i += 1) c = CRC[(c ^ buf[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([len, body, crc]);
}

/** Writes a palette PNG when the image has at most 256 colours, which it should. */
export function writePng(file, img) {
  const palette = new Map();
  const index = new Uint8Array(img.w * img.h);
  let indexed = true;
  for (let i = 0; i < img.w * img.h; i += 1) {
    const a = img.d[i * 4 + 3];
    const key = a === 0 ? 0 : ((img.d[i * 4] << 24) | (img.d[i * 4 + 1] << 16) | (img.d[i * 4 + 2] << 8) | a) >>> 0;
    let p = palette.get(key);
    if (p === undefined) {
      if (palette.size >= 256) {
        indexed = false;
        break;
      }
      p = palette.size;
      palette.set(key, p);
    }
    index[i] = p;
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(img.w, 0);
  ihdr.writeUInt32BE(img.h, 4);
  ihdr[8] = 8;
  ihdr[9] = indexed ? 3 : 6;
  const chunks = [Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr)];
  let raw;
  if (indexed) {
    const plte = Buffer.alloc(palette.size * 3);
    const trns = Buffer.alloc(palette.size);
    for (const [key, p] of palette) {
      plte[p * 3] = (key >>> 24) & 255;
      plte[p * 3 + 1] = (key >>> 16) & 255;
      plte[p * 3 + 2] = (key >>> 8) & 255;
      trns[p] = key & 255;
    }
    chunks.push(chunk('PLTE', plte), chunk('tRNS', trns));
    raw = Buffer.alloc((img.w + 1) * img.h);
    for (let y = 0; y < img.h; y += 1) {
      raw.set(index.subarray(y * img.w, (y + 1) * img.w), y * (img.w + 1) + 1);
    }
  } else {
    raw = Buffer.alloc((img.w * 4 + 1) * img.h);
    for (let y = 0; y < img.h; y += 1) {
      raw.set(img.d.subarray(y * img.w * 4, (y + 1) * img.w * 4), y * (img.w * 4 + 1) + 1);
    }
  }
  chunks.push(chunk('IDAT', zlib.deflateSync(raw, { level: 9 })), chunk('IEND', Buffer.alloc(0)));
  fs.writeFileSync(file, Buffer.concat(chunks));
}

// ---- helpers -----------------------------------------------------------------------------

export const lerp = (a, b, t) => a + (b - a) * t;
export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
export const ease = (t) => t * t * (3 - 2 * t);
