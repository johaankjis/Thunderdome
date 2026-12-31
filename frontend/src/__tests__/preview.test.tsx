import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PreviewPage } from '../pages/PreviewPage';
import { matchRoute, RouterProvider } from '../router';

function renderPreview() {
  return render(
    <RouterProvider initialPath="/preview">
      <PreviewPage />
    </RouterProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('the synthetic arena preview', () => {
  it('has its own route', () => {
    expect(matchRoute('/preview')).toEqual({ name: 'preview' });
  });

  it('always says that it is synthetic, and never calls the API', async () => {
    const fetchSpy = vi.fn(() => Promise.reject(new Error('The preview must not call the API')));
    vi.stubGlobal('fetch', fetchSpy);
    renderPreview();

    expect(screen.getAllByText('SYNTHETIC PREVIEW: not a real fight').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('SAMPLE DATA, not a real fight')).toBeInTheDocument();

    const controls = screen.getByRole('group', { name: 'Preview states' });
    const labels = [
      'Fighter entrance',
      'Waiting for bell',
      'Bell and FIGHT!',
      'Thinking',
      'Punch (Claude Code edits)',
      'Punch (Codex edits)',
      'Combination (edits 3 files)',
      'Test pass',
      'Test failure',
      'Fighter finishes',
      'Grading',
      'Manual review',
      'Claude victory',
      'Codex victory',
      'Draw',
      'No winner',
      'No contest',
      'Setup test, not scored',
    ];
    for (const label of labels) {
      await userEvent.click(within(controls).getByRole('button', { name: label }));
      expect(screen.getAllByText('SYNTHETIC PREVIEW: not a real fight').length).toBeGreaterThanOrEqual(2);
      // Made-up data never carries a LIVE badge.
      expect(screen.queryByText(/^live$/i)).not.toBeInTheDocument();
    }
    expect(within(controls).getByRole('button', { name: 'Play the whole show' })).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('describes the ring in words for each state', async () => {
    renderPreview();
    const controls = screen.getByRole('group', { name: 'Preview states' });
    const ring = () => screen.getByRole('img', { name: /^The ring\./ }).getAttribute('aria-label') ?? '';

    await userEvent.click(within(controls).getByRole('button', { name: 'Punch (Claude Code edits)' }));
    expect(ring()).toContain("Claude Code as Santa's Heavyweight, throws a punch: it edited a file.");

    await userEvent.click(within(controls).getByRole('button', { name: 'Test failure' }));
    expect(ring()).toContain('Codex as the Rebel Reindeer, stumbles: its own test run had 2 failed.');

    await userEvent.click(within(controls).getByRole('button', { name: 'Manual review' }));
    expect(ring()).toContain('Waiting for a ruling.');
    expect(ring()).not.toMatch(/lifts the belt/);

    await userEvent.click(within(controls).getByRole('button', { name: 'Codex victory' }));
    expect(ring()).toContain('Codex as the Rebel Reindeer, lifts the belt');
    expect(screen.getByRole('heading', { name: 'Corner B (Codex) wins on points' })).toBeInTheDocument();

    await userEvent.click(within(controls).getByRole('button', { name: 'No contest' }));
    expect(ring()).toContain('Mrs. Claus waves the fight off.');
    expect(ring()).not.toMatch(/looks disappointed|lifts the belt/);
  });

  it('shows the pre-fight card with the real names and time limit only while waiting for the bell', async () => {
    renderPreview();
    const controls = screen.getByRole('group', { name: 'Preview states' });

    await userEvent.click(within(controls).getByRole('button', { name: 'Waiting for bell' }));
    const card = document.querySelector('.ring-card');
    expect(card).not.toBeNull();
    expect(card?.querySelector('.ring-card__clock')).toHaveAttribute('data-label', '10:00');
    expect(card?.querySelector('.ring-card__name--a')).toHaveAttribute('data-label', 'Claude Code');
    expect(card?.querySelector('.ring-card__name--b')).toHaveAttribute('data-label', 'Codex');
    expect(document.querySelector('.ring-callout')).toBeNull();

    // The bell: the card goes, and FIGHT! is announced for the real bell event only.
    await userEvent.click(within(controls).getByRole('button', { name: 'Bell and FIGHT!' }));
    expect(document.querySelector('.ring-card')).toBeNull();
    expect(document.querySelector('.ring-callout')).toHaveAttribute('data-label', 'FIGHT!');

    // Waiting for a ruling announces nothing.
    await userEvent.click(within(controls).getByRole('button', { name: 'Manual review' }));
    expect(document.querySelector('.ring-card')).toBeNull();
    expect(document.querySelector('.ring-callout')).toBeNull();

    await userEvent.click(within(controls).getByRole('button', { name: 'Claude victory' }));
    expect(document.querySelector('.ring-callout')).toHaveAttribute('data-label', 'WINNER!');
  });
});
