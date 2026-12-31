// Paints every sprite sheet and writes it, with a small manifest, into src/assets/arena.
// Run with: node frontend/art/build.mjs   (add --sheet=DIR for enlarged contact sheets)
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { CLAUS_ANIMS, drawClaus } from './lib/claus.mjs';
import { drawReindeer, drawSanta } from './lib/fighters.mjs';
import { ANIMS } from './lib/poses.mjs';
import { hex, Img, mirrorLight, silhouette, writePng } from './lib/raster.mjs';
import { ELF_CELL, FX_CELL, FX_NAMES, paintBelt, paintElves, paintFx, paintChampionSweater, paintRing, paintTiles, paintTrophy, paintWall, SCENE } from './lib/scene.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const out = path.resolve(here, '../src/assets/arena');
fs.mkdirSync(out, { recursive: true });
const sheetArg = process.argv.find((a) => a.startsWith('--sheet='));
const sheetDir = sheetArg ? path.resolve(sheetArg.slice(8)) : null;
const only = process.argv.find((a) => a.startsWith('--only='))?.slice(7) ?? null;

export const CELL = { w: 176, h: 176, ax: 72, ay: 168 };
const COLS = 8;

/** Cuts the empty margin off a frame. */
function trim(img) {
  let x0 = img.w, y0 = img.h, x1 = 0, y1 = 0;
  for (let y = 0; y < img.h; y += 1) {
    for (let x = 0; x < img.w; x += 1) {
      if (!img.alpha(x, y)) continue;
      x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
    }
  }
  const out = new Img(x1 - x0 + 1, y1 - y0 + 1);
  out.blit(img, -x0, -y0);
  return out;
}

// How many drawn frames each key frame becomes. The extra ones are in-betweens, made by
// blending the numbers of two neighbouring poses, so that movement looks smooth.
const TWEEN = 2;

function blend(a, b, t) {
  const pose = { ...(t < 0.5 ? a : b) };
  for (const key of Object.keys(a)) {
    const from = a[key];
    const to = b[key];
    if (/^bend/.test(key)) continue; // which way an elbow folds cannot be half
    if (typeof from === 'number' && typeof to === 'number') {
      pose[key] = from + (to - from) * t;
    } else if (Array.isArray(from) && Array.isArray(to) && from.every((v) => typeof v === 'number')) {
      pose[key] = from.map((v, i) => v + ((to[i] ?? v) - v) * t);
    }
  }
  return pose;
}

function withInBetweens(def) {
  const frames = [];
  def.frames.forEach((pose, i) => {
    frames.push(pose);
    const next = def.frames[i + 1] ?? (def.loop ? def.frames[0] : null);
    if (!next) return;
    for (let step = 1; step < TWEEN; step += 1) frames.push(blend(pose, next, step / TWEEN));
  });
  return { ...def, frames, ms: def.ms / TWEEN };
}

function fighterSheet(name, draw, facesLeft) {
  const frames = [];
  const manifest = {};
  for (const [anim, keyDef] of Object.entries(ANIMS)) {
    const def = withInBetweens(keyDef);
    manifest[anim] = { start: frames.length, count: def.frames.length, ms: def.ms, loop: def.loop };
    for (const pose of def.frames) {
      const cell = new Img(CELL.w, CELL.h);
      mirrorLight(facesLeft);
      draw(cell, CELL.ax, CELL.ay, pose);
      mirrorLight(false);
      silhouette(cell);
      frames.push(facesLeft ? cell.flipX() : cell);
    }
  }
  const rows = Math.ceil(frames.length / COLS);
  const sheet = new Img(COLS * CELL.w, rows * CELL.h);
  frames.forEach((cell, i) => sheet.blit(cell, (i % COLS) * CELL.w, Math.floor(i / COLS) * CELL.h));
  writePng(path.join(out, `${name}.png`), sheet);
  // Single frames for the pages around the arena.
  writePng(path.join(out, `${name}-ready.png`), trim(frames[manifest.idle.start]));
  writePng(path.join(out, `${name}-champion.png`), trim(frames[manifest.victory.start]));
  if (sheetDir) writePng(path.join(sheetDir, `sheet-${name}.png`), sheet.onto(hex('#6a4a3a')).scale(2));
  return manifest;
}

const CLAUS_CELL = { w: 96, h: 128, ax: 48, ay: 122 };

function clausSheet() {
  const frames = [];
  const anims = {};
  for (const [anim, keyDef] of Object.entries(CLAUS_ANIMS)) {
    const def = withInBetweens(keyDef);
    anims[anim] = { start: frames.length, count: def.frames.length, ms: def.ms, loop: def.loop };
    for (const pose of def.frames) {
      const cell = new Img(CLAUS_CELL.w, CLAUS_CELL.h);
      drawClaus(cell, CLAUS_CELL.ax, CLAUS_CELL.ay, pose);
      silhouette(cell);
      frames.push(cell);
    }
  }
  const rows = Math.ceil(frames.length / COLS);
  const sheet = new Img(COLS * CLAUS_CELL.w, rows * CLAUS_CELL.h);
  frames.forEach((cell, i) => sheet.blit(cell, (i % COLS) * CLAUS_CELL.w, Math.floor(i / COLS) * CLAUS_CELL.h));
  writePng(path.join(out, 'claus.png'), sheet);
  writePng(path.join(out, 'claus-bell.png'), trim(frames[anims.ring.start]));
  writePng(path.join(out, 'claus-list.png'), trim(frames[anims.read.start]));
  writePng(path.join(out, 'claus-shrug.png'), trim(frames[anims.shrug.start]));
  if (sheetDir) writePng(path.join(sheetDir, 'sheet-claus.png'), sheet.onto(hex('#6a4a3a')).scale(3));
  return anims;
}

const manifest = { cell: CELL, cols: COLS, tween: TWEEN, clausCell: CLAUS_CELL };
if (!only || only === 'claus') manifest.clausAnims = clausSheet();
if (!only || only === 'fighters') {
  manifest.anims = fighterSheet('santa', drawSanta, false);
  fighterSheet('reindeer', drawReindeer, true);
}
if (!only || only === 'scene') {
  const wall = paintWall();
  const ring = paintRing();
  writePng(path.join(out, 'wall.png'), wall.img);
  writePng(path.join(out, 'ring.png'), ring);
  writePng(path.join(out, 'elves.png'), paintElves());
  writePng(path.join(out, 'fx.png'), paintFx());
  writePng(path.join(out, 'belt.png'), paintBelt());
  writePng(path.join(out, 'trophy.png'), paintTrophy());
  writePng(path.join(out, 'champion-sweater.png'), paintChampionSweater(2));
  for (const [name, tile] of Object.entries(paintTiles())) writePng(path.join(out, `${name}.png`), tile);
  manifest.scene = SCENE;
  manifest.lights = wall.lights;
  manifest.windows = wall.windows;
  manifest.elfCell = ELF_CELL;
  manifest.fxCell = FX_CELL;
  manifest.fx = FX_NAMES;
  if (sheetDir) {
    const both = new Img(SCENE.w, SCENE.h);
    both.blit(wall.img, 0, 0);
    both.blit(ring, 0, 0);
    writePng(path.join(sheetDir, 'sheet-scene.png'), both.scale(3));
  }
}
if (!only) fs.writeFileSync(path.join(out, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);
for (const file of fs.readdirSync(out)) console.log(file, fs.statSync(path.join(out, file)).size);
