import React from 'react';
import { isSampleModeEnabled } from '../lib/api';
import { Link, useRouter } from '../router';
import { RingsideBellIcon, SpotlightBackdrop } from './RingsideArt';

export function Layout({ children }: { children: React.ReactNode }) {
  const { location } = useRouter();
  const sampleMode = isSampleModeEnabled();

  const isMainActive = location.pathname === '/' || location.pathname === '';
  const isReplaysActive = location.pathname === '/replays';
  const isScoreboardActive = location.pathname === '/scoreboard';

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      {sampleMode ? (
        <div className="sample-mode-ribbon" role="note">
          <strong>Sample data</strong>: development mock mode is active (VITE_USE_SAMPLES=1),
          reading example files from contracts/examples/.
        </div>
      ) : null}

      <header className="marquee-header">
        <SpotlightBackdrop />
        <div className="marquee-header__inner container">
          <div className="brand-lockup">
            <Link to="/" className="brand-link">
              <RingsideBellIcon className="brand-bell" />
              <span className="brand-text">
                <span className="brand-title">THUNDERDOME</span>
                <span className="brand-sub">Two coding tools. One bug. Code decides.</span>
              </span>
            </Link>
          </div>

          <nav className="primary-nav" aria-label="Primary">
            <Link
              to="/"
              className={`nav-link${isMainActive ? ' nav-link--active' : ''}`}
              aria-current={isMainActive ? 'page' : undefined}
            >
              Main Event
            </Link>
            <Link
              to="/replays"
              className={`nav-link${isReplaysActive ? ' nav-link--active' : ''}`}
              aria-current={isReplaysActive ? 'page' : undefined}
            >
              Replays
            </Link>
            <Link
              to="/scoreboard"
              className={`nav-link${isScoreboardActive ? ' nav-link--active' : ''}`}
              aria-current={isScoreboardActive ? 'page' : undefined}
            >
              Scoreboard
            </Link>
          </nav>
        </div>
      </header>

      <main id="main-content" className="main-content container">
        {children}
      </main>

      <footer className="poster-footer">
        <div className="container poster-footer__inner">
          <p className="poster-footer__note">
            Code decides every outcome from visible tests, hidden tests, time, and lines changed.
            Records show which tool is best on these fights, never best overall.
          </p>
          <p className="poster-footer__links">
            <Link to="/owner" className="poster-footer__link">
              Promoter's Office
            </Link>
          </p>
        </div>
      </footer>
    </div>
  );
}
