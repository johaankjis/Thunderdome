// The rules of the snow, with no drawing in them. The layer in components/snow/ draws what
// these functions decide. Snow is decoration: it knows nothing about fights or results.

/** A drift along the bottom of the window: one height per narrow column, in CSS pixels. */
export interface Drift {
  /** Width of one column. */
  col: number;
  heights: Float32Array;
  /** How high each column may grow. It differs per column, so a full drift is uneven. */
  limits: Float32Array;
}

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

/** A lumpy outline between 0.45 and 1 that is the same every time for the same column. */
export function lump(index: number): number {
  const wave =
    Math.sin(index * 0.071) * 0.5 + Math.sin(index * 0.19 + 1.3) * 0.3 + Math.sin(index * 0.47 + 4.1) * 0.2;
  return 0.725 + wave * 0.275;
}

export function makeDrift(width: number, maxHeight: number, col = 4): Drift {
  const count = Math.max(1, Math.ceil(width / col));
  const limits = new Float32Array(count);
  for (let i = 0; i < count; i += 1) {
    limits[i] = Math.max(0, maxHeight) * lump(i);
  }
  return { col, heights: new Float32Array(count), limits };
}

/** A drift for a new window size that keeps the snow that already lay there. */
export function resizeDrift(old: Drift, width: number, maxHeight: number): Drift {
  const next = makeDrift(width, maxHeight, old.col);
  const shared = Math.min(old.heights.length, next.heights.length);
  for (let i = 0; i < shared; i += 1) {
    next.heights[i] = Math.min(old.heights[i] ?? 0, next.limits[i] ?? 0);
  }
  return next;
}

export function driftHeightAt(drift: Drift, x: number): number {
  const index = clamp(Math.floor(x / drift.col), 0, drift.heights.length - 1);
  return drift.heights[index] ?? 0;
}

export function driftTotal(drift: Drift): number {
  let total = 0;
  for (const height of drift.heights) {
    total += height;
  }
  return total;
}

/**
 * Lets `amount` of snow land at x. It rolls downhill to a lower neighbour first, so piles
 * spread out instead of growing into towers. Returns how much stayed; the rest did not fit.
 */
export function settle(drift: Drift, x: number, amount: number, slope = 2): number {
  const { heights, limits } = drift;
  let index = clamp(Math.floor(x / drift.col), 0, heights.length - 1);
  for (let step = 0; step < 12; step += 1) {
    const here = heights[index] ?? 0;
    const left = index > 0 ? (heights[index - 1] ?? 0) : Infinity;
    const right = index < heights.length - 1 ? (heights[index + 1] ?? 0) : Infinity;
    const lower = Math.min(left, right);
    const full = here >= (limits[index] ?? 0);
    if (lower < here - slope || (full && lower < here)) {
      index += left <= right ? -1 : 1;
    } else {
      break;
    }
  }
  const room = (limits[index] ?? 0) - (heights[index] ?? 0);
  const stays = clamp(amount, 0, Math.max(0, room));
  heights[index] = (heights[index] ?? 0) + stays;
  return stays;
}

/**
 * A pointer or a finger pushes through the drift at x. Most of the snow under it is moved to
 * the side it is pushed toward, and the rest is thrown up. Returns how much was thrown up, so
 * the caller can let it fall again. No snow is made here.
 */
export function push(drift: Drift, x: number, radius: number, direction: number): number {
  const { heights, col } = drift;
  const first = clamp(Math.floor((x - radius) / col), 0, heights.length - 1);
  const last = clamp(Math.floor((x + radius) / col), 0, heights.length - 1);
  let taken = 0;
  for (let i = first; i <= last; i += 1) {
    const take = (heights[i] ?? 0) * 0.75;
    heights[i] = (heights[i] ?? 0) - take;
    taken += take;
  }
  if (taken <= 0) {
    return 0;
  }
  const toSide = taken * 0.6;
  const sides = direction > 0 ? [1] : direction < 0 ? [-1] : [-1, 1];
  let placed = 0;
  const chunks = 6;
  for (const side of sides) {
    for (let chunk = 0; chunk < chunks; chunk += 1) {
      const target = x + side * (radius + col * (1 + chunk * 2));
      placed += settle(drift, target, toSide / (chunks * sides.length), 6);
    }
  }
  return taken - placed;
}

/** The "Shovel the snow" button. */
export function shovel(drift: Drift): void {
  drift.heights.fill(0);
}

/** Still snow for people who asked for no motion: a drift that is already partly there. */
export function fillStill(drift: Drift, fraction: number): void {
  for (let i = 0; i < drift.heights.length; i += 1) {
    drift.heights[i] = (drift.limits[i] ?? 0) * clamp(fraction, 0, 1);
  }
}

export interface SnowBudget {
  /** How many flakes fall at once. */
  flakes: number;
  /** How high the drift may get, in CSS pixels. */
  driftHeight: number;
  /** How much one landing flake adds to its column. */
  flakeAmount: number;
  /** How long a cap on a panel edge takes to grow, in milliseconds. */
  capMs: number;
}

/**
 * How much snow a window gets. Small screens get fewer flakes and a lower drift, and a
 * running fight gets calm snow so that the fight stays easy to follow.
 */
export function snowBudget(width: number, height: number, calm: boolean): SnowBudget {
  const small = width < 600;
  const most = small ? 36 : 150;
  const base = clamp(Math.round(width / (small ? 11 : 9)), 12, most);
  const flakes = calm ? Math.max(8, Math.round(base * 0.4)) : base;
  const driftHeight = small ? 22 : 40;
  // Sized so that a full-speed drift is mostly grown after a minute or so.
  const landingsPerSecond = (flakes * 60) / Math.max(200, height);
  const flakeAmount = clamp((0.72 * driftHeight * width) / (landingsPerSecond * 70 * 4), 1, 14);
  return { flakes, driftHeight, flakeAmount, capMs: calm ? 150000 : 70000 };
}

/** How full a cap is after some more time, from 0 to 1. */
export function growCap(amount: number, dtMs: number, capMs: number): number {
  return clamp(amount + Math.max(0, dtMs) / capMs, 0, 1);
}

export interface CapPiece {
  x: number;
  width: number;
  height: number;
}

/**
 * The soft cap of snow on the top edge of a panel, as a few stacked slabs. It only ever sits
 * above the edge and stays at most `maxHeight` high, so it cannot cover what is in the panel.
 */
export function capPieces(width: number, amount: number, seed: number, maxHeight = 6): CapPiece[] {
  const full = clamp(amount, 0, 1);
  if (full < 0.08 || width < 40) {
    return [];
  }
  const inset = 6;
  const span = width - inset * 2;
  const height = Math.max(2, Math.round((full * maxHeight) / 2) * 2);
  const pieces: CapPiece[] = [{ x: inset, width: span, height: Math.min(2, height) }];
  if (height > 2) {
    // Lumps of different lengths on top of the first thin layer.
    let at = inset + 4 + (seed % 9);
    let n = seed;
    while (at < inset + span - 16) {
      n = (n * 1103515245 + 12345) & 0x7fffffff;
      const lumpWidth = Math.min(inset + span - 6 - at, 18 + (n % 46));
      const lumpHeight = Math.min(height, 4 + ((n >> 8) % 2) * 2);
      pieces.push({ x: at, width: lumpWidth, height: lumpHeight });
      at += lumpWidth + 4 + ((n >> 4) % 22);
    }
  }
  return pieces;
}
