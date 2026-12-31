import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { Layout } from '../components/Layout';
import {
  capPieces,
  driftHeightAt,
  driftTotal,
  fillStill,
  growCap,
  makeDrift,
  push,
  resizeDrift,
  settle,
  shovel,
  snowBudget,
} from '../lib/snow';
import { RouterProvider } from '../router';

describe('the drift', () => {
  it('starts empty and has an uneven upper limit', () => {
    const drift = makeDrift(400, 40);
    expect(drift.heights).toHaveLength(100);
    expect(driftTotal(drift)).toBe(0);
    const limits = Array.from(drift.limits);
    expect(Math.max(...limits)).toBeLessThanOrEqual(40);
    expect(Math.min(...limits)).toBeGreaterThan(40 * 0.4);
    expect(Math.max(...limits) - Math.min(...limits)).toBeGreaterThan(5);
  });

  it('lets a flake land where it falls', () => {
    const drift = makeDrift(400, 40);
    expect(settle(drift, 200, 2)).toBe(2);
    expect(driftHeightAt(drift, 200)).toBe(2);
    expect(driftTotal(drift)).toBe(2);
  });

  it('spreads a pile out instead of growing a tower', () => {
    const drift = makeDrift(400, 40);
    for (let i = 0; i < 60; i += 1) {
      settle(drift, 200, 2);
    }
    expect(driftTotal(drift)).toBeCloseTo(120);
    // One tower would be 120 high. The pile is a low heap that reaches well to both sides.
    expect(driftHeightAt(drift, 200)).toBeLessThan(30);
    expect(driftHeightAt(drift, 188)).toBeGreaterThan(0);
    expect(driftHeightAt(drift, 212)).toBeGreaterThan(0);
  });

  it('stops growing at its limit, so it can never climb up the page', () => {
    const drift = makeDrift(200, 20);
    for (let i = 0; i < 5000; i += 1) {
      settle(drift, (i * 37) % 200, 3);
    }
    for (let i = 0; i < drift.heights.length; i += 1) {
      expect(drift.heights[i]).toBeLessThanOrEqual((drift.limits[i] ?? 0) + 0.001);
    }
    expect(Math.max(...Array.from(drift.heights))).toBeLessThanOrEqual(20);
    // A full drift takes no more snow.
    expect(settle(drift, 100, 3)).toBe(0);
  });

  it('is pushed aside by a pointer without making or losing snow', () => {
    const drift = makeDrift(400, 40);
    fillStill(drift, 0.5);
    const before = driftTotal(drift);
    const under = driftHeightAt(drift, 200);
    const thrown = push(drift, 200, 22, 1);
    expect(driftHeightAt(drift, 200)).toBeLessThan(under * 0.5);
    expect(thrown).toBeGreaterThan(0);
    expect(driftTotal(drift) + thrown).toBeCloseTo(before, 3);
    // The snow went to the side it was pushed toward.
    expect(driftHeightAt(drift, 232)).toBeGreaterThan(driftHeightAt(drift, 168));
  });

  it('pushing bare ground does nothing', () => {
    const drift = makeDrift(400, 40);
    expect(push(drift, 200, 22, 0)).toBe(0);
    expect(driftTotal(drift)).toBe(0);
  });

  it('is cleared by the shovel and can pile up again', () => {
    const drift = makeDrift(400, 40);
    fillStill(drift, 0.8);
    shovel(drift);
    expect(driftTotal(drift)).toBe(0);
    expect(settle(drift, 100, 2)).toBe(2);
  });

  it('keeps its snow when the window changes size', () => {
    const drift = makeDrift(400, 40);
    settle(drift, 100, 3);
    const wider = resizeDrift(drift, 800, 40);
    expect(wider.heights).toHaveLength(200);
    expect(driftHeightAt(wider, 100)).toBe(3);
    const lower = resizeDrift(wider, 800, 1);
    expect(driftHeightAt(lower, 100)).toBeLessThanOrEqual(1);
  });
});

describe('how much snow a window gets', () => {
  it('caps the flakes, and gives a small screen fewer and a lower drift', () => {
    const laptop = snowBudget(1440, 900, false);
    const huge = snowBudget(5000, 1400, false);
    const phone = snowBudget(390, 844, false);
    expect(laptop.flakes).toBeLessThanOrEqual(150);
    expect(huge.flakes).toBe(150);
    expect(phone.flakes).toBeLessThanOrEqual(36);
    expect(phone.flakes).toBeLessThan(laptop.flakes);
    expect(phone.driftHeight).toBeLessThan(laptop.driftHeight);
  });

  it('is calmer while a fight is running', () => {
    const normal = snowBudget(1440, 900, false);
    const calm = snowBudget(1440, 900, true);
    expect(calm.flakes).toBeLessThan(normal.flakes / 2);
    expect(calm.capMs).toBeGreaterThan(normal.capMs);
  });
});

describe('snow caps on panel edges', () => {
  it('grow slowly and stop when full', () => {
    expect(growCap(0, 35000, 70000)).toBeCloseTo(0.5);
    expect(growCap(0.9, 35000, 70000)).toBe(1);
    expect(growCap(0.4, -5, 70000)).toBe(0.4);
  });

  it('show nothing until some snow has fallen, and nothing on a narrow edge', () => {
    expect(capPieces(300, 0, 5)).toEqual([]);
    expect(capPieces(30, 1, 5)).toEqual([]);
  });

  it('stay thin and inside the edge they sit on', () => {
    for (const amount of [0.2, 0.6, 1]) {
      const pieces = capPieces(300, amount, 12345);
      expect(pieces.length).toBeGreaterThan(0);
      for (const piece of pieces) {
        expect(piece.height).toBeLessThanOrEqual(6);
        expect(piece.x).toBeGreaterThanOrEqual(0);
        expect(piece.x + piece.width).toBeLessThanOrEqual(300);
      }
    }
    expect(capPieces(300, 1, 12345)).toEqual(capPieces(300, 1, 12345));
  });
});

describe('the snow controls', () => {
  it('offers Pause snow and Shovel the snow, and works where no canvas exists', async () => {
    render(
      <RouterProvider initialPath="/">
        <Layout>
          <p>Page</p>
        </Layout>
      </RouterProvider>,
    );
    const group = screen.getByRole('group', { name: 'Snow' });
    expect(group).toBeInTheDocument();
    const pause = screen.getByRole('button', { name: 'Pause snow' });
    expect(pause).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(pause);
    expect(screen.getByRole('button', { name: 'Resume snow' })).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(screen.getByRole('button', { name: 'Shovel the snow' }));
    await userEvent.click(screen.getByRole('button', { name: 'Resume snow' }));
    expect(screen.getByRole('button', { name: 'Pause snow' })).toBeInTheDocument();
    // The snow itself is decoration and is hidden from assistive technology.
    for (const canvas of document.querySelectorAll('canvas.snow-layer')) {
      expect(canvas).toHaveAttribute('aria-hidden', 'true');
    }
    expect(screen.getByText('Page')).toBeInTheDocument();
  });
});
