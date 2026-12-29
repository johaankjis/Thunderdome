import React from 'react';
import { Link } from '../router';

export function LoadingState({ message = 'Loading ringside data...' }: { message?: string }) {
  return (
    <section className="state-box state-box--loading" role="status" aria-live="polite">
      <div className="loading-bars" aria-hidden="true">
        <span />
        <span />
        <span />
      </div>
      <p className="state-box__title">{message}</p>
    </section>
  );
}

export function ErrorState({
  title = 'Could not load data',
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <section className="state-box state-box--error" role="alert">
      <h2 className="state-box__title">{title}</h2>
      <p className="state-box__text">{message}</p>
      {onRetry ? (
        <div className="state-box__actions">
          <button type="button" className="btn btn--primary" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : null}
    </section>
  );
}

export function EmptyState({
  title,
  message,
  action,
}: {
  title: string;
  message: string;
  action?: React.ReactNode;
}) {
  return (
    <section className="state-box state-box--empty">
      <h2 className="state-box__title">{title}</h2>
      <p className="state-box__text">{message}</p>
      {action ? <div className="state-box__actions">{action}</div> : null}
    </section>
  );
}

export function NotFoundState({
  title = 'Page not found',
  message = 'No bout or screen exists at that address.',
}: {
  title?: string;
  message?: string;
}) {
  return (
    <section className="state-box state-box--not-found">
      <h1 className="poster-title">{title}</h1>
      <p className="state-box__text">{message}</p>
      <div className="state-box__actions">
        <Link to="/" className="btn btn--primary">
          Back to Main Event
        </Link>
        <Link to="/replays" className="btn btn--secondary">
          Browse Replays
        </Link>
        <Link to="/scoreboard" className="btn btn--secondary">
          Open Scoreboard
        </Link>
      </div>
    </section>
  );
}
