import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AudioControls } from '../components/audio/AudioControls';
import {
  AUDIO_PREFS_KEY,
  AudioEngine,
  DEFAULT_AUDIO_PREFS,
  loopPoints,
  musicLevelForPhase,
  musicPosition,
  parseAudioPrefs,
  soundForMove,
  soundForPhase,
} from '../lib/audio';
import type { ArenaPhase, FighterMove } from '../lib/arenaDirector';

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe('saved sound preferences', () => {
  it('are silent when nothing was saved or the saved text is broken', () => {
    expect(DEFAULT_AUDIO_PREFS).toEqual({ music: false, sfx: false, volume: 0.6 });
    expect(parseAudioPrefs(null)).toEqual(DEFAULT_AUDIO_PREFS);
    expect(parseAudioPrefs('not json')).toEqual(DEFAULT_AUDIO_PREFS);
    expect(parseAudioPrefs('"on"')).toEqual(DEFAULT_AUDIO_PREFS);
    expect(parseAudioPrefs('{"music":"yes","sfx":1}')).toEqual(DEFAULT_AUDIO_PREFS);
  });

  it('are read back and kept inside safe limits', () => {
    expect(parseAudioPrefs('{"music":true,"sfx":true,"volume":0.3}')).toEqual({ music: true, sfx: true, volume: 0.3 });
    expect(parseAudioPrefs('{"music":true,"volume":9}').volume).toBe(1);
    expect(parseAudioPrefs('{"volume":-2}').volume).toBe(0);
  });
});

describe('which real event makes which sound', () => {
  it('plays a punch for an edit, a stumble for a failed test run and a cheer for a passed one', () => {
    expect(soundForMove('jab')).toBe('punch');
    expect(soundForMove('combo')).toBe('combo');
    expect(soundForMove('stumble')).toBe('stumble');
    expect(soundForMove('cheer')).toBe('cheer');
  });

  it('keeps every other move silent, and no move ever sounds like a win', () => {
    const quiet: FighterMove[] = ['offstage', 'entrance', 'idle', 'think', 'guard', 'corner', 'victory', 'gift', 'sad'];
    for (const move of quiet) {
      expect(soundForMove(move)).toBeNull();
    }
  });

  it('celebrates only in the winner phase, which comes from the recorded decision', () => {
    const phases: ArenaPhase[] = [
      'not_started',
      'preparing',
      'fighting',
      'grading',
      'review',
      'stopping',
      'winner',
      'draw',
      'no_winner',
      'unscored',
      'no_contest',
      'finished',
    ];
    const celebrating = phases.filter((phase) => soundForPhase(phase) === 'victory');
    expect(celebrating).toEqual(['winner']);
    expect(soundForPhase('review')).toBeNull();
    expect(soundForPhase('grading')).toBe('drumroll');
    expect(soundForPhase('preparing')).toBe('jingle');
    expect(soundForPhase('draw')).toBe('draw');
    expect(soundForPhase('no_contest')).toBe('no_result');
    expect(soundForPhase('no_winner')).toBe('no_result');
    expect(soundForPhase('unscored')).toBe('no_result');
  });

  it('turns the music down for preparation and grading and up for the fight', () => {
    expect(musicLevelForPhase('fighting')).toBe(1);
    expect(musicLevelForPhase('preparing')).toBeLessThan(musicLevelForPhase('fighting'));
    expect(musicLevelForPhase('grading')).toBeLessThan(musicLevelForPhase('preparing'));
    expect(musicLevelForPhase('review')).toBe(musicLevelForPhase('grading'));
    expect(musicLevelForPhase(null)).toBeGreaterThan(0);
    expect(musicLevelForPhase('winner')).toBeLessThanOrEqual(1);
  });
});

describe('the sound controls', () => {
  it('start with everything off, save nothing and load nothing', () => {
    const fetchSpy = vi.fn(() => Promise.reject(new Error('Nothing may be loaded while silent')));
    vi.stubGlobal('fetch', fetchSpy);
    render(<AudioControls engine={new AudioEngine()} />);

    expect(screen.getByRole('group', { name: 'Sound' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Music: off' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('button', { name: 'Sound effects: off' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('slider', { name: 'Volume 6 of 10' })).toHaveValue('6');
    expect(window.localStorage.length).toBe(0);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('remember each choice locally', async () => {
    render(<AudioControls engine={new AudioEngine()} />);

    await userEvent.click(screen.getByRole('button', { name: 'Sound effects: off' }));
    expect(screen.getByRole('button', { name: 'Sound effects: on' })).toHaveAttribute('aria-pressed', 'true');
    expect(parseAudioPrefs(window.localStorage.getItem(AUDIO_PREFS_KEY))).toEqual({ music: false, sfx: true, volume: 0.6 });

    fireEvent.change(screen.getByRole('slider'), { target: { value: '3' } });
    expect(screen.getByRole('slider', { name: 'Volume 3 of 10' })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Music: off' }));
    expect(screen.getByRole('button', { name: 'Music: on' })).toBeInTheDocument();
    expect(parseAudioPrefs(window.localStorage.getItem(AUDIO_PREFS_KEY))).toEqual({ music: true, sfx: true, volume: 0.3 });

    await userEvent.click(screen.getByRole('button', { name: 'Music: on' }));
    await userEvent.click(screen.getByRole('button', { name: 'Sound effects: on' }));
    expect(parseAudioPrefs(window.localStorage.getItem(AUDIO_PREFS_KEY))).toEqual({ music: false, sfx: false, volume: 0.3 });
  });

  it('show a saved choice again on the next visit', () => {
    window.localStorage.setItem(AUDIO_PREFS_KEY, JSON.stringify({ music: true, sfx: false, volume: 0.9 }));
    render(<AudioControls engine={new AudioEngine()} />);
    expect(screen.getByRole('button', { name: 'Music: on' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sound effects: off' })).toBeInTheDocument();
    expect(screen.getByRole('slider')).toHaveValue('9');
    // This test environment has no Web Audio, and the control says so instead of failing.
    expect(screen.getByText('This browser cannot play it.')).toBeInTheDocument();
  });

  it('do nothing harmful when a sound is asked for where no audio exists', () => {
    const engine = new AudioEngine();
    engine.change({ sfx: true, music: true });
    expect(() => {
      engine.play('punch');
      engine.play('victory');
      engine.setStage('grading');
      engine.setStage(null);
      engine.stopStingers();
    }).not.toThrow();
  });
});

describe('the looping music', () => {
  it('repeats without the silence that MP3 files add, and keeps every note', () => {
    const data = new Float32Array(1000).fill(0.2);
    data.fill(0, 0, 50);
    data.fill(0, 990);
    expect(loopPoints([data], 1000)).toEqual({ start: 0.05, end: 0.99 });
    // A sound in either channel counts, and a long quiet intro is music, so it stays.
    const other = new Float32Array(1000).fill(0.2);
    expect(loopPoints([data, other], 1000)).toEqual({ start: 0, end: 1 });
    expect(loopPoints([new Float32Array(1000)], 1000)).toEqual({ start: 0.1, end: 0.9 });
  });

  it('knows its position across repeats', () => {
    const loop = { start: 1, end: 11 };
    expect(musicPosition(0, 5, loop)).toBe(5);
    expect(musicPosition(0, 11, loop)).toBe(1);
    expect(musicPosition(4, 30, loop)).toBe(4);
    expect(musicPosition(4, -1, loop)).toBe(4);
  });

  /** A stand-in for Web Audio with a clock that the test moves. */
  function fakeAudio() {
    const sources: { start: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn>; loop: boolean }[] = [];
    const clock = { now: 0 };
    const param = () => ({ value: 1, setTargetAtTime: vi.fn(), setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn(), cancelScheduledValues: vi.fn() });
    class FakeContext {
      state = 'running';
      destination = {};
      get currentTime() {
        return clock.now;
      }
      resume = () => Promise.resolve();
      createGain = () => ({ gain: param(), connect: vi.fn(), disconnect: vi.fn() });
      createBufferSource = () => {
        const source = { buffer: null, loop: false, loopStart: 0, loopEnd: 0, connect: vi.fn(), start: vi.fn(), stop: vi.fn() };
        sources.push(source);
        return source;
      };
      decodeAudioData = () =>
        Promise.resolve({ numberOfChannels: 1, sampleRate: 10, getChannelData: () => new Float32Array(500).fill(0.2) });
    }
    vi.stubGlobal('AudioContext', FakeContext);
    const fetchSpy = vi.fn((_url: string) => Promise.resolve({ ok: true, arrayBuffer: () => Promise.resolve(new ArrayBuffer(8)) }));
    vi.stubGlobal('fetch', fetchSpy);
    return { sources, clock, fetchSpy };
  }

  it('uses one looping player through every stage and page, and resumes where it was paused', async () => {
    const { sources, clock, fetchSpy } = fakeAudio();
    const engine = new AudioEngine();
    engine.change({ music: true });
    engine.change({ volume: 0.4 });
    await vi.waitFor(() => expect(engine.getSnapshot().music).toBe('playing'));
    const phases: (ArenaPhase | null)[] = ['not_started', 'preparing', 'fighting', 'grading', 'review', 'winner', 'draw', 'no_contest', 'finished', null];
    for (const phase of phases) {
      engine.setStage(phase);
    }
    engine.stopStingers();
    engine.change({ sfx: true });
    engine.change({ sfx: false });
    expect(sources).toHaveLength(1);
    expect(sources[0]!.loop).toBe(true);
    expect(sources[0]!.start).toHaveBeenCalledWith(0, 0);
    expect(sources[0]!.stop).not.toHaveBeenCalled();

    clock.now = 70; // One whole loop of 50 seconds, and 20 more.
    engine.change({ music: false });
    expect(sources[0]!.stop).toHaveBeenCalledTimes(1);
    clock.now = 100;
    engine.change({ music: true });
    expect(sources).toHaveLength(2);
    expect(sources[1]!.start).toHaveBeenCalledWith(100, 20);
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    // Switching off and on at once: the new player waits for the old one to end.
    engine.change({ music: false });
    engine.change({ music: true });
    const [when] = sources[2]!.start.mock.calls[0] as [number, number];
    const [ended] = sources[1]!.stop.mock.calls[0] as [number];
    expect(when).toBeGreaterThanOrEqual(ended);
    expect(fetchSpy.mock.calls[0]![0]).toBe('/audio/christmas-snowball-fight-loop.mp3');
  });
});
