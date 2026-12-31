import { useEffect, useRef } from 'react';
import {
  capPieces,
  driftHeightAt,
  fillStill,
  growCap,
  makeDrift,
  push,
  resizeDrift,
  settle,
  shovel,
  snowBudget,
  type Drift,
} from '../../lib/snow';
import { canvasWorks, onTick, prefersReducedMotion } from '../../lib/ticker';
import { snowShouldBeCalm } from './snowMood';

// Falling flakes and the drift are drawn behind the page panels. Only the thin caps on the
// top edges of panels are drawn in front, in the gaps above them.
const CAP_EDGES =
  '.main-content, .card, .bout-poster, .ring-stage, .clock-bar, .bug-brief-panel, .decision-banner, .scorecard, .state-box, .hero-ring, .kind-banner, .poster-footer';
// Places where nobody should be playing with snow.
const NO_PLAY = 'form, .owner-card, .owner-inline-bar, .review-corner, .review-form, .review-files, table';

interface Flake {
  x: number;
  y: number;
  speed: number;
  sway: number;
  size: number;
}

interface Loose {
  x: number;
  y: number;
  vx: number;
  vy: number;
  amount: number;
}

interface Cap {
  left: number;
  top: number;
  width: number;
  seed: number;
  state: { amount: number };
}

export interface SnowLayerProps {
  paused: boolean;
  /** Goes up by one each time "Shovel the snow" is pressed. */
  shovelCount: number;
}

export function SnowLayer({ paused, shovelCount }: SnowLayerProps) {
  const backRef = useRef<HTMLCanvasElement | null>(null);
  const frontRef = useRef<HTMLCanvasElement | null>(null);
  const pausedRef = useRef(paused);
  const shovelRef = useRef<() => void>(() => undefined);
  const wakeRef = useRef<() => void>(() => undefined);

  useEffect(() => {
    pausedRef.current = paused;
    wakeRef.current();
  }, [paused]);

  useEffect(() => {
    if (shovelCount > 0) {
      shovelRef.current();
    }
  }, [shovelCount]);

  useEffect(() => {
    const back = backRef.current;
    const front = frontRef.current;
    if (!back || !front || !canvasWorks()) {
      return undefined;
    }
    const backCtx = back.getContext('2d');
    const frontCtx = front.getContext('2d');
    if (!backCtx || !frontCtx) {
      return undefined;
    }
    const still = prefersReducedMotion();
    let width = 0;
    let height = 0;
    let calm = snowShouldBeCalm();
    let budget = snowBudget(1, 1, calm);
    let drift: Drift = makeDrift(1, 0);
    let flakes: Flake[] = [];
    let loose: Loose[] = [];
    let caps: Cap[] = [];
    const capStates = new WeakMap<Element, { amount: number }>();
    let scrollY = window.scrollY;
    let stickyBottom = 0;
    let frontDirty = true;
    let capClock = 0;
    let lastPointer: { x: number; y: number } | null = null;
    let queued = 0;
    let outline = new Float32Array(0);

    const newFlake = (anywhere: boolean): Flake => ({
      x: Math.random() * width,
      y: anywhere ? Math.random() * height : -6,
      speed: 34 + Math.random() * 58,
      sway: Math.random() * Math.PI * 2,
      size: Math.random() < 0.3 ? 3 : 2,
    });

    const measure = () => {
      const next: Cap[] = [];
      const edges = document.querySelectorAll(CAP_EDGES);
      let seed = 7;
      for (const el of edges) {
        seed += 31;
        const rect = el.getBoundingClientRect();
        if (rect.width < 120 || rect.height === 0) {
          continue;
        }
        let state = capStates.get(el);
        if (!state) {
          state = { amount: still ? 0.7 : 0 };
          capStates.set(el, state);
        }
        next.push({ left: rect.left, top: rect.top + window.scrollY, width: rect.width, seed, state });
      }
      caps = next;
      const bar = document.querySelector('.preview-controls');
      const barRect = bar?.getBoundingClientRect();
      stickyBottom = barRect && barRect.top <= 1 ? barRect.bottom : 0;
      frontDirty = true;
    };

    const resize = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      for (const canvas of [back, front]) {
        canvas.width = width;
        canvas.height = height;
      }
      calm = snowShouldBeCalm();
      budget = snowBudget(width, height, calm);
      const hadSnow = drift.heights.length > 1;
      drift = resizeDrift(drift, width, budget.driftHeight);
      if (still && !hadSnow) {
        fillStill(drift, 0.6);
      }
      if (!still) {
        while (flakes.length < budget.flakes) {
          flakes.push(newFlake(true));
        }
        flakes.length = Math.min(flakes.length, budget.flakes);
      }
      measure();
      drawAll();
    };

    const drawBack = (now: number) => {
      backCtx.clearRect(0, 0, width, height);
      backCtx.fillStyle = '#ffffff';
      for (const flake of flakes) {
        backCtx.fillRect(Math.round(flake.x), Math.round(flake.y), flake.size, flake.size);
      }
      for (const bit of loose) {
        backCtx.fillRect(Math.round(bit.x), Math.round(bit.y), 3, 3);
      }
      // The outline is the average of neighbouring columns, so the drift reads as soft heaps.
      const { col, heights } = drift;
      const count = heights.length;
      if (outline.length !== count) {
        outline = new Float32Array(count);
      }
      for (let i = 0; i < count; i += 1) {
        let sum = 0;
        let n = 0;
        for (let k = Math.max(0, i - 3); k <= Math.min(count - 1, i + 3); k += 1) {
          sum += heights[k] ?? 0;
          n += 1;
        }
        outline[i] = Math.round(sum / n / 2) * 2;
      }
      backCtx.fillStyle = '#e6eefb';
      for (let i = 0; i < count; i += 1) {
        const h = outline[i] ?? 0;
        if (h > 0) {
          backCtx.fillRect(i * col, height - h, col, h);
        }
      }
      backCtx.fillStyle = '#ffffff';
      for (let i = 0; i < count; i += 1) {
        const h = outline[i] ?? 0;
        if (h > 0) {
          backCtx.fillRect(i * col, height - h, col, 2);
        }
      }
      backCtx.fillStyle = '#c3d3ee';
      for (let i = 0; i < count; i += 3) {
        const h = outline[i] ?? 0;
        if (h > 10) {
          backCtx.fillRect(i * col, height - 4 - ((i * 7) % Math.max(1, Math.floor(h - 8))), 2, 2);
        }
      }
      void now;
    };

    const drawFront = () => {
      frontDirty = false;
      frontCtx.clearRect(0, 0, width, height);
      for (const cap of caps) {
        const y = Math.round(cap.top - scrollY);
        if (y < 8 || y > height || y < stickyBottom + 8) {
          continue;
        }
        const pieces = capPieces(cap.width, cap.state.amount, cap.seed);
        for (const [index, piece] of pieces.entries()) {
          frontCtx.fillStyle = index === 0 ? '#e6eefb' : '#ffffff';
          frontCtx.fillRect(Math.round(cap.left + piece.x), y - piece.height, Math.round(piece.width), piece.height);
        }
      }
    };

    const drawAll = () => {
      drawBack(0);
      drawFront();
    };

    const step = (now: number, dt: number) => {
      if (pausedRef.current || still) {
        return;
      }
      const wantCalm = snowShouldBeCalm();
      if (wantCalm !== calm) {
        calm = wantCalm;
        budget = snowBudget(width, height, calm);
        flakes.length = Math.min(flakes.length, budget.flakes);
        while (flakes.length < budget.flakes) {
          flakes.push(newFlake(false));
        }
      }
      const seconds = dt / 1000;
      const pace = calm ? 0.75 : 1;
      for (const flake of flakes) {
        flake.y += flake.speed * pace * seconds;
        flake.x += Math.sin(now / 900 + flake.sway) * 14 * seconds;
        if (flake.y >= height - driftHeightAt(drift, flake.x)) {
          settle(drift, flake.x, budget.flakeAmount);
          Object.assign(flake, newFlake(false));
        }
      }
      if (loose.length > 0) {
        for (const bit of loose) {
          bit.vy += 520 * seconds;
          bit.x += bit.vx * seconds;
          bit.y += bit.vy * seconds;
        }
        loose = loose.filter((bit) => {
          if (bit.vy > 0 && bit.y >= height - driftHeightAt(drift, bit.x)) {
            settle(drift, bit.x, bit.amount, 6);
            return false;
          }
          return bit.x > -20 && bit.x < width + 20;
        });
      }
      capClock += dt;
      if (capClock > 600) {
        for (const cap of caps) {
          cap.state.amount = growCap(cap.state.amount, capClock, budget.capMs);
        }
        capClock = 0;
        frontDirty = true;
      }
      drawBack(now);
      if (frontDirty) {
        drawFront();
      }
    };

    const once = () => {
      if (queued === 0) {
        queued = window.requestAnimationFrame(() => {
          queued = 0;
          drawAll();
        });
      }
    };

    const onScroll = () => {
      scrollY = window.scrollY;
      const bar = document.querySelector('.preview-controls');
      if (bar) {
        const rect = bar.getBoundingClientRect();
        stickyBottom = rect.top <= 1 ? rect.bottom : 0;
      }
      frontDirty = true;
      if (pausedRef.current || still) {
        once();
      }
    };

    const play = (x: number, y: number, target: EventTarget | null) => {
      const before = lastPointer;
      lastPointer = { x, y };
      if (pausedRef.current) {
        return;
      }
      const el = target instanceof Element ? target : null;
      if (el && el.closest(NO_PLAY)) {
        return;
      }
      const dx = before ? x - before.x : 0;
      let changed = false;
      // Snow caps: brushing one knocks it off its edge.
      for (const cap of caps) {
        const top = cap.top - scrollY;
        if (cap.state.amount > 0.1 && y > top - 10 && y < top + 4 && x > cap.left && x < cap.left + cap.width) {
          cap.state.amount = 0;
          frontDirty = true;
          changed = true;
          if (!still) {
            for (let i = 0; i < 6 && loose.length < 70; i += 1) {
              loose.push({ x: x + (Math.random() - 0.5) * 50, y: top - 4, vx: (Math.random() - 0.5) * 120, vy: -60 - Math.random() * 90, amount: 0 });
            }
          }
        }
      }
      // The drift: only in the margins, never on top of a panel.
      const overPanel = el !== null && el.closest('.marquee-header, .main-content, .poster-footer') !== null;
      if (!overPanel && y > height - budget.driftHeight - 12 && driftHeightAt(drift, x) > 1) {
        const thrown = push(drift, x, 22, Math.sign(dx));
        changed = true;
        if (still) {
          // Without motion the thrown snow is put straight back beside the pointer.
          settle(drift, x - 40, thrown / 2, 6);
          settle(drift, x + 40, thrown / 2, 6);
        } else {
          const bits = Math.min(10, Math.ceil(thrown / 6));
          for (let i = 0; i < bits && loose.length < 70; i += 1) {
            loose.push({
              x: x + (Math.random() - 0.5) * 30,
              y: height - 6,
              vx: Math.sign(dx) * 60 + (Math.random() - 0.5) * 160,
              vy: -140 - Math.random() * 160,
              amount: thrown / bits,
            });
          }
        }
      }
      if (changed && still) {
        once();
      }
    };

    const onPointer = (event: PointerEvent) => play(event.clientX, event.clientY, event.target);
    const onTouch = (event: TouchEvent) => {
      const touch = event.touches[0];
      if (touch) {
        play(touch.clientX, touch.clientY, event.target);
      }
    };

    shovelRef.current = () => {
      shovel(drift);
      loose = [];
      for (const cap of caps) {
        cap.state.amount = 0;
      }
      drawAll();
    };
    wakeRef.current = once;

    resize();
    const stop = still ? () => undefined : onTick(step);
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(() => { measure(); if (pausedRef.current || still) { once(); } }) : null;
    observer?.observe(document.body);
    // Pages change and data arrives without the window changing size, so look again now and then.
    const timer = window.setInterval(() => {
      measure();
      if (pausedRef.current || still) {
        once();
      }
    }, 2000);
    window.addEventListener('resize', resize);
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('pointermove', onPointer, { passive: true });
    window.addEventListener('touchmove', onTouch, { passive: true });

    return () => {
      stop();
      observer?.disconnect();
      window.clearInterval(timer);
      window.removeEventListener('resize', resize);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('pointermove', onPointer);
      window.removeEventListener('touchmove', onTouch);
      if (queued !== 0) {
        window.cancelAnimationFrame(queued);
      }
      shovelRef.current = () => undefined;
      wakeRef.current = () => undefined;
    };
  }, []);

  return (
    <>
      <canvas ref={backRef} className="snow-layer snow-layer--back" aria-hidden="true" />
      <canvas ref={frontRef} className="snow-layer snow-layer--front" aria-hidden="true" />
    </>
  );
}

export interface SnowControlsProps {
  paused: boolean;
  onTogglePause: () => void;
  onShovel: () => void;
}

export function SnowControls({ paused, onTogglePause, onShovel }: SnowControlsProps) {
  return (
    <div className="snow-controls" role="group" aria-label="Snow">
      <button type="button" className="snow-btn" aria-pressed={paused} onClick={onTogglePause}>
        {paused ? 'Resume snow' : 'Pause snow'}
      </button>
      <button type="button" className="snow-btn" onClick={onShovel}>
        Shovel the snow
      </button>
    </div>
  );
}
