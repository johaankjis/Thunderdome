import { fightKindLabel, fightStatusBadge } from '../lib/format';
import type { FightKind, FightStatus } from '../types/api';

export function KindBanner({ kind }: { kind: FightKind }) {
  if (kind === 'sample') {
    return (
      <div className="kind-banner kind-banner--sample" role="note">
        <span className="kind-banner__tag">SAMPLE</span>
        <div className="kind-banner__body">
          <strong className="kind-banner__headline">SAMPLE DATA, not a real fight</strong>
          <span className="kind-banner__detail">
            Built with stand-in tools to show the screens. Never mixed into official records.
          </span>
        </div>
      </div>
    );
  }

  if (kind === 'experiment') {
    return (
      <div className="kind-banner kind-banner--experiment" role="note">
        <span className="kind-banner__tag">EXPERIMENT</span>
        <div className="kind-banner__body">
          <strong className="kind-banner__headline">Setup test, not scored</strong>
          <span className="kind-banner__detail">
            A setup check run on a test bug. No winner, no points, and no belt are awarded.
          </span>
        </div>
      </div>
    );
  }

  return (
    <div className="kind-banner kind-banner--official" role="note">
      <span className="kind-banner__tag">OFFICIAL</span>
      <div className="kind-banner__body">
        <strong className="kind-banner__headline">Official fight</strong>
        <span className="kind-banner__detail">
          Real bug graded by hidden tests under the fight rules.
        </span>
      </div>
    </div>
  );
}

export function KindBadge({ kind }: { kind: FightKind }) {
  return (
    <span className={`badge badge--kind-${kind}`}>
      {kind === 'sample'
        ? 'SAMPLE DATA'
        : kind === 'experiment'
          ? 'SETUP TEST, NOT SCORED'
          : fightKindLabel(kind).toUpperCase()}
    </span>
  );
}

export function StatusBadge({ status }: { status: FightStatus }) {
  const { label, isLive } = fightStatusBadge(status);
  return (
    <span className={`badge badge--status-${status}`}>
      {isLive ? <span className="live-dot" aria-hidden="true" /> : null}
      {label}
    </span>
  );
}
