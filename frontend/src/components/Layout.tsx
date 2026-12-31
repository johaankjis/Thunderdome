import React, { useEffect, useRef, useState } from 'react';
import { isSampleModeEnabled } from '../lib/api';
import { Link, useRouter } from '../router';
import { AudioControls, EnableSound } from './audio/AudioControls';
import { RingsideBellIcon, SpotlightBackdrop } from './RingsideArt';
import { SnowControls, SnowLayer } from './snow/SnowLayer';

export function Layout({ children }: { children: React.ReactNode }) {
  const { location } = useRouter();
  const sampleMode = isSampleModeEnabled();
  // Decoration only, and kept in memory only: a reload starts the snow again.
  const [snowPaused, setSnowPaused] = useState(false);
  const [shovelCount, setShovelCount] = useState(0);

  const isMainActive = location.pathname === '/' || location.pathname === '';
  const isReplaysActive = location.pathname === '/replays';
  const isScoreboardActive = location.pathname === '/scoreboard';

  // A page change gets a short transition. It is only a picture: the page below is already
  // the new one, and nothing waits for the animation.
  const [turn, setTurn] = useState(0);
  const [turning, setTurning] = useState(false);
  const firstPage = useRef(true);
  useEffect(() => {
    if (firstPage.current) {
      firstPage.current = false;
      return undefined;
    }
    setTurn((value) => value + 1);
    setTurning(true);
    const timer = window.setTimeout(() => setTurning(false), 700);
    return () => window.clearTimeout(timer);
  }, [location.pathname]);

  return (
    <div className="app-shell">
      {turning ? <div key={turn} className="page-curtain" aria-hidden="true" /> : null}
      <SnowLayer paused={snowPaused} shovelCount={shovelCount} />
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
                <span className="brand-edition">Ugly Sweater Showdown</span>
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
        <div className="container marquee-header__snow">
          <AudioControls />
          <SnowControls
            paused={snowPaused}
            onTogglePause={() => setSnowPaused((value) => !value)}
            onShovel={() => setShovelCount((count) => count + 1)}
          />
        </div>
      </header>

      <EnableSound />

      <main id="main-content" className={`main-content container${turning ? ' main-content--turning' : ''}`}>
        {children}
      </main>

      <footer className="poster-footer">
        <div className="container poster-footer__inner">
          <div>
            <p className="poster-footer__note">
              Code decides every outcome from visible tests, hidden tests, time, and lines changed.
              Records show which tool is best on these fights, never best overall.
            </p>
            <p className="poster-footer__hackmas">
              The Hack-mas edition, knitted for Fly.io Hack-mas 2026. An entry, not a winner: the
              judges decide that.
            </p>
          </div>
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
