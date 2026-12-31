import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import replayKnockoutJson from '../../../contracts/examples/replay-f_sample_knockout.json';
import { DecisionPanel } from '../components/DecisionPanel';
import { ReviewPanel } from '../components/ReviewPanel';
import { reviewRulingLabel } from '../lib/format';
import type { Corner, Fight, Grade, Replay, Review } from '../types/api';

const base = (replayKnockoutJson as unknown as Replay).fight;

const VALID: Grade = {
  valid: true,
  applied: true,
  visible: { passed: 4, total: 4 },
  hidden: { passed: 6, total: 6 },
  invalid_reasons: [],
};
const FAILED: Grade = { ...VALID, valid: false, hidden: { passed: 3, total: 6 }, invalid_reasons: ['hidden_tests_failed'] };

const review = (ruling: Review['ruling'], evidence: string, note: string | null = null): Review => ({
  code: 'ungraded_change',
  evidence,
  ruling,
  note,
});

function cornerWith(corner: Corner, grade: Grade, reviews: Review[]): Corner {
  return { ...corner, grade, reviews, fouls: [] };
}

/** A finished fight whose corners carry the four kinds of review point. */
function finishedFight(a: Corner, b: Corner): Fight {
  return { ...base, corners: { a, b } };
}

/** The same fight while it still waits for the owner. */
function waitingFight(a: Corner, b: Corner): Fight {
  return { ...base, status: 'grading', stage: null, decision: null, ended_at: null, corners: { a, b } };
}

describe('the label on a manual review point', () => {
  it('failed without ruling: says that no ruling is needed, because the fix failed grading', () => {
    expect(reviewRulingLabel(review(null, 'x'), FAILED, false)).toBe('No ruling needed: this fix failed grading.');
    // Also while the other corner still waits for the owner.
    expect(reviewRulingLabel(review(null, 'x'), FAILED, true)).toBe('No ruling needed: this fix failed grading.');
  });

  it('valid waiting: says that it is waiting for a ruling', () => {
    expect(reviewRulingLabel(review(null, 'x'), VALID, true)).toBe('WAITING FOR A RULING');
    expect(reviewRulingLabel(review(null, 'x'), null, true)).toBe('WAITING FOR A RULING');
  });

  it('allowed: says ALLOWED, whatever the grade', () => {
    expect(reviewRulingLabel(review('allowed', 'x'), VALID, false)).toBe('ALLOWED');
    expect(reviewRulingLabel(review('allowed', 'x'), FAILED, true)).toBe('ALLOWED');
  });

  it('foul: says RULED A FOUL, whatever the grade', () => {
    expect(reviewRulingLabel(review('foul', 'x'), VALID, false)).toBe('RULED A FOUL');
    expect(reviewRulingLabel(review('foul', 'x'), FAILED, true)).toBe('RULED A FOUL');
  });

  it('keeps the old words for a valid fix that was never ruled on in a fight that is over', () => {
    expect(reviewRulingLabel(review(null, 'x'), VALID, false)).toBe('NOT RULED ON');
  });
});

describe('DecisionPanel review points', () => {
  it('failed without ruling: does not claim the point was skipped by mistake', () => {
    const fight = finishedFight(
      cornerWith(base.corners.a, VALID, []),
      cornerWith(base.corners.b, FAILED, [review(null, 'notes/scratch.txt')]),
    );
    render(<DecisionPanel fight={fight} mode="replay" decisionRevealed={true} />);

    const item = screen.getByText('notes/scratch.txt').closest('li') as HTMLElement;
    expect(
      within(item).getByText(
        'No ruling needed: this fix failed grading. Point: Changed files that are not graded',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/NOT RULED ON/)).not.toBeInTheDocument();
    expect(screen.queryByText(/WAITING FOR A RULING/)).not.toBeInTheDocument();
  });

  it('allowed: shows ALLOWED with the saved reason', () => {
    const fight = finishedFight(
      cornerWith(base.corners.a, VALID, [review('allowed', 'notes/wishlist.txt', 'A note file only.')]),
      cornerWith(base.corners.b, FAILED, []),
    );
    render(<DecisionPanel fight={fight} mode="replay" decisionRevealed={true} />);

    const item = screen.getByText('notes/wishlist.txt').closest('li') as HTMLElement;
    expect(within(item).getByText('ALLOWED: Changed files that are not graded')).toBeInTheDocument();
    expect(within(item).getByText('A note file only.')).toBeInTheDocument();
    expect(screen.queryByText(/No ruling needed/)).not.toBeInTheDocument();
  });

  it('foul: shows RULED A FOUL with the saved reason', () => {
    const fight = finishedFight(
      cornerWith(base.corners.a, VALID, [review('foul', 'tests/test_route.py', 'It removed a check.')]),
      cornerWith(base.corners.b, FAILED, []),
    );
    render(<DecisionPanel fight={fight} mode="replay" decisionRevealed={true} />);

    const item = screen.getByText('tests/test_route.py').closest('li') as HTMLElement;
    expect(within(item).getByText('RULED A FOUL: Changed files that are not graded')).toBeInTheDocument();
    expect(within(item).getByText('It removed a check.')).toBeInTheDocument();
  });

  it('a hidden decision shows no review labels at all', () => {
    const fight = finishedFight(
      cornerWith(base.corners.a, VALID, [review('allowed', 'notes/wishlist.txt')]),
      cornerWith(base.corners.b, FAILED, [review(null, 'notes/scratch.txt')]),
    );
    render(<DecisionPanel fight={fight} mode="replay" decisionRevealed={false} />);
    expect(screen.queryByText(/ALLOWED/)).not.toBeInTheDocument();
    expect(screen.queryByText(/No ruling needed/)).not.toBeInTheDocument();
  });
});

describe('ReviewPanel while a fight waits for a ruling', () => {
  it('valid waiting and failed without ruling: only the valid fix waits', () => {
    const fight = waitingFight(
      cornerWith(base.corners.a, VALID, [review(null, 'notes/wishlist.txt')]),
      cornerWith(base.corners.b, FAILED, [review(null, 'notes/scratch.txt')]),
    );
    render(
      <ReviewPanel fight={fight} token={null} onUpdated={() => undefined} onUnauthorized={() => undefined} />,
    );

    const waiting = screen.getByText('notes/wishlist.txt').closest('li') as HTMLElement;
    expect(
      within(waiting).getByText('WAITING FOR A RULING: Changed files that are not graded'),
    ).toBeInTheDocument();

    const settled = screen.getByText('notes/scratch.txt').closest('li') as HTMLElement;
    expect(
      within(settled).getByText(/No ruling needed: this fix failed grading\. Point:\s+Changed files that are not graded/),
    ).toBeInTheDocument();
    expect(within(settled).queryByText(/WAITING FOR A RULING/)).not.toBeInTheDocument();
  });

  it('shows test counts on the Nice or Naughty List only when the grade exists', () => {
    const fight = waitingFight(
      cornerWith(base.corners.a, VALID, [review(null, 'notes/wishlist.txt')]),
      { ...base.corners.b, grade: null, reviews: [], fouls: [] },
    );
    render(
      <ReviewPanel fight={fight} token={null} onUpdated={() => undefined} onUnauthorized={() => undefined} />,
    );
    expect(screen.getByText('Nice: valid fix')).toBeInTheDocument();
    expect(screen.getByText('Not graded yet.')).toBeInTheDocument();
    expect(screen.queryByText(/Naughty:/)).not.toBeInTheDocument();
  });
});
