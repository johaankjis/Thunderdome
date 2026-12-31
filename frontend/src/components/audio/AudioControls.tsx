import { useEffect, useState, useSyncExternalStore } from 'react';
import { audio as sharedAudio, type AudioEngine } from '../../lib/audio';

function SleighBellIcon() {
  return (
    <svg className="audio-controls__icon" viewBox="0 0 16 16" width="28" height="28" aria-hidden="true" shapeRendering="crispEdges">
      <rect x="6" y="1" width="4" height="2" fill="#7a4b12" />
      <rect x="4" y="3" width="8" height="2" fill="#f2c94c" />
      <rect x="3" y="5" width="10" height="6" fill="#e0a82e" />
      <rect x="4" y="5" width="3" height="2" fill="#fff0a8" />
      <rect x="3" y="9" width="10" height="2" fill="#b47a14" />
      <rect x="4" y="11" width="8" height="2" fill="#b47a14" />
      <rect x="7" y="8" width="2" height="5" fill="#2a1408" />
      <rect x="5" y="9" width="6" height="1" fill="#2a1408" />
    </svg>
  );
}

/** Music, sound effects and volume. Everything starts off, and nothing plays before a click. */
export function AudioControls({ engine }: { engine?: AudioEngine }) {
  const audio = engine ?? sharedAudio;
  const { prefs, music, supported } = useSyncExternalStore(audio.subscribe, audio.getSnapshot, audio.getSnapshot);

  // On a narrow screen the settings fold away behind one button, to keep the header short.
  const [open, setOpen] = useState(false);

  // A visitor who chose sound on an earlier visit gets it back with their first click or key.
  useEffect(() => audio.arm(), [audio]);

  // Shown as steps, not as a percentage: percentages on this site are only ever real rates.
  const step = Math.round(prefs.volume * 10);
  const musicNote = !prefs.music
    ? null
    : !supported
      ? 'This browser cannot play it.'
      : music === 'loading'
        ? 'Loading the music.'
        : music === 'failed'
          ? 'The music could not be loaded.'
          : music === 'waiting'
            ? 'Starts with your next click.'
            : null;

  return (
    <div className={`audio-controls${open ? ' audio-controls--open' : ''}`} role="group" aria-label="Sound">
      <button
        type="button"
        className="snow-btn audio-btn audio-controls__toggle"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        Sound settings
      </button>
      <div className="audio-controls__panel">
      <SleighBellIcon />
      <button
        type="button"
        className="snow-btn audio-btn"
        aria-pressed={prefs.music}
        onClick={() => audio.change({ music: !prefs.music })}
      >
        Music: {prefs.music ? 'on' : 'off'}
      </button>
      <button
        type="button"
        className="snow-btn audio-btn"
        aria-pressed={prefs.sfx}
        onClick={() => audio.change({ sfx: !prefs.sfx })}
      >
        Sound effects: {prefs.sfx ? 'on' : 'off'}
      </button>
      <label className="audio-controls__volume">
        <span>Volume {step} of 10</span>
        <input
          type="range"
          min={0}
          max={10}
          step={1}
          value={step}
          onChange={(event) => audio.change({ volume: Number(event.target.value) / 10 })}
        />
      </label>
      {musicNote ? <span className="audio-controls__note">{musicNote}</span> : null}
      </div>
    </div>
  );
}
