// The one animation loop of the app. The arena and the snow both draw from it, and it stops
// completely while the tab is hidden or nobody is listening.
type Tick = (now: number, dtMs: number) => void;

const listeners = new Set<Tick>();
let frame = 0;
let last = 0;
let watching = false;

function loop(now: number) {
  const dt = last === 0 ? 16 : Math.min(64, now - last);
  last = now;
  for (const listener of listeners) {
    listener(now, dt);
  }
  frame = listeners.size > 0 && !document.hidden ? window.requestAnimationFrame(loop) : 0;
}

function wake() {
  if (frame === 0 && listeners.size > 0 && !document.hidden) {
    last = 0;
    frame = window.requestAnimationFrame(loop);
  }
}

/** Calls `listener` once per frame until the returned function is called. */
export function onTick(listener: Tick): () => void {
  if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
    return () => undefined;
  }
  if (!watching) {
    watching = true;
    document.addEventListener('visibilitychange', wake);
  }
  listeners.add(listener);
  wake();
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && frame !== 0) {
      window.cancelAnimationFrame(frame);
      frame = 0;
    }
  };
}

export function prefersReducedMotion(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}

/** True when this browser can draw on a canvas. It cannot in the test environment. */
export function canvasWorks(): boolean {
  return typeof window !== 'undefined' && 'CanvasRenderingContext2D' in window;
}
