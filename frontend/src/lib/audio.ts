// Music and sound effects. Everything here is optional decoration: the site works the same with
// no sound at all. Sound starts when a visitor enters an arena, by starting a fight, opening a
// replay or opening the demonstration, unless that visitor has switched it off before.
//
// Sound effects are made in the browser with Web Audio, so they are original and add no files.
// The music is one local file that is only downloaded when music starts.
//
// Sounds follow the same real events as the ring animation. A victory sound can only come from
// the "winner" phase, which the arena director only reaches from the recorded decision.
import type { ArenaPhase, FighterMove } from './arenaDirector';

// Not in Git: scripts/dev/install-music.sh puts it in frontend/public/audio.
const MUSIC_URL = `${import.meta.env.BASE_URL}audio/christmas-snowball-fight-loop.mp3`;

export interface AudioPrefs {
  music: boolean;
  sfx: boolean;
  /** From 0 to 1. */
  volume: number;
}

/** What the visitor chose with the switches. Null means that they never touched that switch. */
export interface AudioChoice {
  music: boolean | null;
  sfx: boolean | null;
  volume: number;
}

export const DEFAULT_AUDIO_CHOICE: AudioChoice = { music: null, sfx: null, volume: 0.8 };
export const AUDIO_PREFS_KEY = 'thunderdome.audio.v2';
/** The older format saved "off" for a switch nobody had touched, so its "off" means nothing. */
export const OLD_AUDIO_PREFS_KEY = 'thunderdome.audio.v1';

/** Reads a saved choice. Anything missing or odd counts as not chosen. */
export function parseAudioChoice(raw: string | null, old = false): AudioChoice {
  if (!raw) {
    return { ...DEFAULT_AUDIO_CHOICE };
  }
  try {
    const data: unknown = JSON.parse(raw);
    if (typeof data !== 'object' || data === null) {
      return { ...DEFAULT_AUDIO_CHOICE };
    }
    const saved = data as Record<string, unknown>;
    const volume =
      typeof saved.volume === 'number' && Number.isFinite(saved.volume)
        ? Math.min(1, Math.max(0, saved.volume))
        : DEFAULT_AUDIO_CHOICE.volume;
    const choice = (value: unknown) => (value === true ? true : value === false && !old ? false : null);
    return { music: choice(saved.music), sfx: choice(saved.sfx), volume };
  } catch {
    return { ...DEFAULT_AUDIO_CHOICE };
  }
}

export type SoundName =
  | 'bell'
  | 'sleigh'
  | 'jingle'
  | 'punch'
  | 'combo'
  | 'stumble'
  | 'cheer'
  | 'drumroll'
  | 'victory'
  | 'draw'
  | 'no_result';

/** The sound for a move that just began. Most moves are silent. */
export function soundForMove(move: FighterMove): SoundName | null {
  switch (move) {
    case 'jab':
      return 'punch';
    case 'combo':
      return 'combo';
    case 'stumble':
      return 'stumble';
    case 'cheer':
      return 'cheer';
    default:
      return null;
  }
}

/** The sound for entering a stage of the fight. Only the "winner" phase celebrates. */
export function soundForPhase(phase: ArenaPhase): SoundName | null {
  switch (phase) {
    case 'preparing':
      return 'jingle';
    case 'grading':
      return 'drumroll';
    case 'winner':
      return 'victory';
    case 'draw':
      return 'draw';
    case 'no_winner':
    case 'no_contest':
    case 'unscored':
      return 'no_result';
    default:
      return null;
  }
}

export interface LoopPoints {
  start: number;
  end: number;
}

/**
 * Where the music repeats, in seconds. An MP3 file has a moment of silence added at its ends,
 * which would be a small gap in every loop. Only that silence is skipped, never a note.
 */
export function loopPoints(channels: Float32Array[], sampleRate: number): LoopPoints {
  const length = channels[0]?.length ?? 0;
  const most = Math.min(Math.floor(sampleRate * 0.1), Math.floor(length / 4));
  const silent = (i: number) => channels.every((data) => Math.abs(data[i] ?? 0) < 0.0005);
  let first = 0;
  while (first < most && silent(first)) {
    first += 1;
  }
  let last = length;
  while (last > length - most && silent(last - 1)) {
    last -= 1;
  }
  return { start: first / sampleRate, end: last / sampleRate };
}

/** Where the music is after playing for a while from a position, counting its repeats. */
export function musicPosition(from: number, elapsed: number, loop: LoopPoints): number {
  const at = from + Math.max(0, elapsed);
  const span = loop.end - loop.start;
  return at < loop.end || span <= 0 ? at : loop.start + ((at - loop.start) % span);
}

/** How loud the music is for a stage of the fight, from 0 to 1. Null means no ring on screen. */
export function musicLevelForPhase(phase: ArenaPhase | null): number {
  switch (phase) {
    case null:
      return 0.85;
    case 'not_started':
    case 'preparing':
      return 0.8;
    case 'fighting':
      return 1;
    case 'grading':
    case 'review':
    case 'stopping':
      return 0.7;
    default:
      return 0.85;
  }
}

/** Sounds that are important enough to turn the music down, and never overlap each other. */
const STINGER_SECONDS: Partial<Record<SoundName, number>> = {
  bell: 2.2,
  sleigh: 1.5,
  jingle: 4.4,
  drumroll: 2.6,
  victory: 3.2,
  draw: 2.2,
  no_result: 1.4,
};

// The music stays in front: effects sit under it, and it only dips a little for the big ones.
const MUSIC_LEVEL = 0.8;
const SFX_LEVEL = 0.5;

type MusicState = 'off' | 'loading' | 'playing' | 'waiting' | 'failed';

export interface AudioSnapshot {
  prefs: AudioPrefs;
  /** "waiting" means sound is switched on but the browser still needs a click or a key press. */
  music: MusicState;
  /** False where the browser has no Web Audio, such as the test environment. */
  supported: boolean;
  /** True when an arena should have sound and the browser is holding it back. */
  blocked: boolean;
}

type ContextCtor = typeof AudioContext;

function contextCtor(): ContextCtor | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const w = window as unknown as { AudioContext?: ContextCtor; webkitAudioContext?: ContextCtor };
  return w.AudioContext ?? w.webkitAudioContext ?? null;
}

/** False only when the browser is sure that nobody has clicked or pressed a key here yet. */
function hadGesture(): boolean {
  const activation = (navigator as { userActivation?: { hasBeenActive: boolean } }).userActivation;
  return activation?.hasBeenActive !== false;
}

export class AudioEngine {
  private choice: AudioChoice = { ...DEFAULT_AUDIO_CHOICE };
  private prefs: AudioPrefs = { music: false, sfx: false, volume: DEFAULT_AUDIO_CHOICE.volume };
  /** True once an arena was entered: from then on, a switch nobody touched counts as on. */
  private begun = false;
  private blocked = false;
  private blockedTimer = 0;
  private waking: Promise<void> | null = null;
  private loaded = false;
  private ctx: AudioContext | null = null;
  private master: GainNode | null = null;
  private musicGain: GainNode | null = null;
  private sfxGain: GainNode | null = null;
  private buffer: AudioBuffer | null = null;
  private loading: Promise<void> | null = null;
  private loop: LoopPoints = { start: 0, end: 0 };
  /** The one music player, or null while music is off. */
  private source: AudioBufferSourceNode | null = null;
  private fade: GainNode | null = null;
  /** Where the music goes on, and when the current player started from there. */
  private position = 0;
  private startedAt = 0;
  private freeAt = 0;
  private noise: AudioBuffer | null = null;
  private stinger: GainNode | null = null;
  private level = musicLevelForPhase(null);
  private duckUntil = 0;
  private duckTimer = 0;
  private lastPlayed = new Map<SoundName, number>();
  private musicState: MusicState = 'off';
  private listeners = new Set<() => void>();
  private snapshot: AudioSnapshot | null = null;
  private disarm: (() => void) | null = null;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  getSnapshot = (): AudioSnapshot => {
    if (!this.loaded) {
      this.loaded = true;
      try {
        const saved = window.localStorage.getItem(AUDIO_PREFS_KEY);
        this.choice =
          saved !== null
            ? parseAudioChoice(saved)
            : parseAudioChoice(window.localStorage.getItem(OLD_AUDIO_PREFS_KEY), true);
      } catch {
        this.choice = { ...DEFAULT_AUDIO_CHOICE };
      }
      this.settle();
      this.musicState = this.prefs.music ? 'waiting' : 'off';
    }
    if (!this.snapshot) {
      this.snapshot = { prefs: this.prefs, music: this.musicState, supported: contextCtor() !== null, blocked: this.blocked };
    }
    return this.snapshot;
  };

  /** What is on right now: the visitor's own choice, and otherwise on inside an arena. */
  private settle() {
    const { music, sfx, volume } = this.choice;
    this.prefs = { music: music ?? this.begun, sfx: sfx ?? this.begun, volume };
  }

  private emit() {
    this.snapshot = null;
    for (const listener of this.listeners) {
      listener();
    }
  }

  private setMusicState(state: MusicState) {
    if (this.musicState !== state) {
      this.musicState = state;
      this.emit();
    }
  }

  /**
   * An arena was entered: a fight was started, or a replay or the demonstration was opened.
   * Called inside the visitor's click where there is one. On a page that was opened directly
   * the browser allows no sound yet, so the visitor is asked for a click instead.
   */
  begin() {
    this.getSnapshot();
    if (!this.begun) {
      this.begun = true;
      this.settle();
      if (this.prefs.music && !this.source) {
        this.musicState = 'waiting';
      }
      this.emit();
    }
    if ((!this.prefs.music && !this.prefs.sfx) || contextCtor() === null) {
      return;
    }
    if (hadGesture()) {
      this.unlock();
    }
    this.arm();
    this.checkBlocked();
  }

  /**
   * Sound cannot start by itself: browsers need a click, a tap or a key press first. This
   * tries again on each one until the sound really runs. It does nothing while sound is off.
   */
  arm() {
    const { prefs } = this.getSnapshot();
    if (this.disarm || (!prefs.music && !prefs.sfx) || contextCtor() === null || this.ctx?.state === 'running') {
      return;
    }
    // A finger only counts when it is lifted, so the press alone is not enough on a phone.
    const kinds = ['pointerdown', 'pointerup', 'touchend', 'click', 'keydown'];
    const start = () => {
      if (this.ctx?.state !== 'running' && hadGesture() && (this.prefs.music || this.prefs.sfx)) {
        this.unlock();
      }
    };
    for (const kind of kinds) {
      window.addEventListener(kind, start, true);
    }
    this.disarm = () => {
      this.disarm = null;
      for (const kind of kinds) {
        window.removeEventListener(kind, start, true);
      }
    };
  }

  /** Shows the "Enable Sound" button when an arena should have sound and still has none. */
  private checkBlocked() {
    window.clearTimeout(this.blockedTimer);
    const held = () =>
      this.begun && (this.prefs.music || this.prefs.sfx) && contextCtor() !== null && this.ctx?.state !== 'running';
    const show = () => {
      const blocked = held();
      if (blocked !== this.blocked) {
        this.blocked = blocked;
        this.emit();
      }
    };
    if (held() && hadGesture()) {
      // The browser needs a moment to start its sound. Ask only if it does not.
      this.blockedTimer = window.setTimeout(show, 700);
    } else {
      show();
    }
  }

  /** The browser started, paused or resumed the sound. */
  private onState = () => {
    if (this.ctx?.state === 'running') {
      this.disarm?.();
      if (this.source) {
        this.setMusicState('playing');
      }
      this.apply();
    } else {
      if (this.source) {
        this.setMusicState('waiting');
      }
      this.arm();
    }
    this.checkBlocked();
  };

  /** Called from the visitor's own click on a sound control. */
  change(next: Partial<AudioPrefs>) {
    this.getSnapshot();
    this.choice = { ...this.choice, ...next };
    this.settle();
    try {
      window.localStorage.setItem(AUDIO_PREFS_KEY, JSON.stringify(this.choice));
      window.localStorage.removeItem(OLD_AUDIO_PREFS_KEY);
    } catch {
      // Private browsing may refuse storage. The choice still holds for this visit.
    }
    this.emit();
    if (this.prefs.music || this.prefs.sfx) {
      this.unlock();
    }
    this.apply();
    this.checkBlocked();
  }

  private unlock() {
    const Ctor = contextCtor();
    if (!Ctor) {
      return;
    }
    if (!this.ctx) {
      try {
        // An iPhone with its ringer off mutes sound that does not say it is for listening.
        const session = (navigator as { audioSession?: { type: string } }).audioSession;
        if (session) {
          session.type = 'playback';
        }
        const ctx = new Ctor();
        this.ctx = ctx;
        ctx.onstatechange = this.onState;
        this.master = ctx.createGain();
        this.musicGain = ctx.createGain();
        this.sfxGain = ctx.createGain();
        this.musicGain.gain.value = 0;
        this.musicGain.connect(this.master);
        this.sfxGain.connect(this.master);
        this.master.connect(ctx.destination);
        document.addEventListener('visibilitychange', this.onVisibility);
      } catch {
        this.ctx = null;
        return;
      }
    }
    if (this.ctx.state !== 'running') {
      this.waking = this.ctx.resume().then(this.onState, () => undefined);
    }
    this.apply();
  }

  /** Music goes on in a hidden tab. A phone may still have paused it, so wake it on return. */
  private onVisibility = () => {
    if (this.ctx && !document.hidden && this.ctx.state !== 'running' && (this.prefs.music || this.prefs.sfx)) {
      void this.ctx.resume();
    }
  };

  private apply() {
    const { ctx, master, sfxGain } = this;
    if (!ctx || !master || !sfxGain) {
      return;
    }
    const now = ctx.currentTime;
    master.gain.setTargetAtTime(this.prefs.volume, now, 0.05);
    sfxGain.gain.setTargetAtTime(this.prefs.sfx ? SFX_LEVEL : 0, now, 0.03);
    if (!this.prefs.sfx) {
      this.stopStingers();
    }
    if (this.prefs.music) {
      this.startMusic();
    } else {
      this.stopMusic();
    }
    this.applyMusicLevel();
  }

  private musicTarget(): number {
    const ducked = this.ctx && this.ctx.currentTime < this.duckUntil ? 0.7 : 1;
    return this.prefs.music && this.source ? MUSIC_LEVEL * this.level * ducked : 0;
  }

  private applyMusicLevel(timeConstant = 0.45) {
    const { ctx, musicGain } = this;
    if (!ctx || !musicGain) {
      return;
    }
    musicGain.gain.setTargetAtTime(this.musicTarget(), ctx.currentTime, timeConstant);
  }

  private startMusic() {
    const { ctx, musicGain } = this;
    if (!ctx || !musicGain || this.source) {
      return;
    }
    if (!this.buffer) {
      this.setMusicState('loading');
      if (!this.loading) {
        this.loading = fetch(MUSIC_URL)
          .then((response) => {
            if (!response.ok) {
              throw new Error('The music file could not be loaded');
            }
            return response.arrayBuffer();
          })
          .then((data) => ctx.decodeAudioData(data))
          .then((buffer) => {
            this.buffer = buffer;
            const channels = Array.from({ length: buffer.numberOfChannels }, (_, i) => buffer.getChannelData(i));
            this.loop = loopPoints(channels, buffer.sampleRate);
            this.loading = null;
            if (this.prefs.music) {
              this.startMusic();
            }
          })
          .catch(() => {
            this.loading = null;
            this.setMusicState('failed');
          });
      }
      return;
    }
    const source = ctx.createBufferSource();
    source.buffer = this.buffer;
    source.loop = true;
    source.loopStart = this.loop.start;
    source.loopEnd = this.loop.end;
    const fade = ctx.createGain();
    source.connect(fade);
    fade.connect(musicGain);
    // Never two at once: a new player waits until the last one has fallen silent.
    this.startedAt = Math.max(ctx.currentTime, this.freeAt);
    source.start(this.startedAt, this.position);
    this.source = source;
    this.fade = fade;
    // The track opens gently by itself, so a slow fade on top would hide its first seconds.
    fade.gain.setValueAtTime(0, this.startedAt);
    fade.gain.linearRampToValueAtTime(1, this.startedAt + 0.05);
    musicGain.gain.cancelScheduledValues(ctx.currentTime);
    musicGain.gain.setValueAtTime(this.musicTarget(), ctx.currentTime);
    this.setMusicState(ctx.state === 'running' ? 'playing' : 'waiting');
  }

  private stopMusic() {
    const { ctx, fade, source } = this;
    if (this.musicState !== 'failed' || !this.prefs.music) {
      this.setMusicState('off');
    }
    if (!ctx || !fade || !source) {
      return;
    }
    const now = ctx.currentTime;
    this.position = musicPosition(this.position, now - this.startedAt, this.loop);
    this.freeAt = Math.max(now, this.startedAt) + 0.08;
    this.source = null;
    this.fade = null;
    fade.gain.setValueAtTime(1, now);
    fade.gain.linearRampToValueAtTime(0, now + 0.07);
    source.onended = () => fade.disconnect();
    source.stop(this.freeAt);
  }

  /** The ring tells the music how present to be. Null means that no ring is on screen. */
  setStage(phase: ArenaPhase | null) {
    this.level = musicLevelForPhase(phase);
    this.applyMusicLevel(0.7);
  }

  stopStingers() {
    const { ctx, stinger } = this;
    if (ctx && stinger) {
      stinger.gain.cancelScheduledValues(ctx.currentTime);
      stinger.gain.setTargetAtTime(0, ctx.currentTime, 0.03);
      window.setTimeout(() => stinger.disconnect(), 300);
    }
    this.stinger = null;
  }

  /** Plays one effect, if effects are on. Asking twice at once plays it once. */
  play(name: SoundName) {
    const { ctx, sfxGain } = this;
    if (ctx && this.waking && ctx.state !== 'running' && this.prefs.sfx) {
      // The click that asked for this sound is still waking the browser's sound up.
      const asked = performance.now();
      void this.waking.then(() => {
        if (ctx.state === 'running' && performance.now() - asked < 500) {
          this.play(name);
        }
      });
      return;
    }
    if (!ctx || !sfxGain || !this.prefs.sfx || ctx.state !== 'running' || document.hidden) {
      return;
    }
    const now = ctx.currentTime;
    const last = this.lastPlayed.get(name);
    if (last !== undefined && now - last < 0.12) {
      return;
    }
    this.lastPlayed.set(name, now);
    let out: AudioNode = sfxGain;
    const seconds = STINGER_SECONDS[name];
    if (seconds !== undefined) {
      // One important sound at a time: a new one replaces the old one.
      this.stopStingers();
      const bus = ctx.createGain();
      bus.connect(sfxGain);
      this.stinger = bus;
      out = bus;
      window.setTimeout(() => {
        if (this.stinger === bus) {
          this.stinger = null;
        }
        bus.disconnect();
      }, (seconds + 1.5) * 1000);
      this.duckUntil = now + seconds;
      this.applyMusicLevel(0.08);
      window.clearTimeout(this.duckTimer);
      this.duckTimer = window.setTimeout(() => this.applyMusicLevel(0.6), seconds * 1000 + 30);
    }
    const t = now + 0.01;
    switch (name) {
      case 'bell':
        // A short run-up under READY?, then three strikes of the ring bell under FIGHT!
        [659.25, 783.99, 987.77].forEach((freq, i) => {
          this.tone(out, { type: 'triangle', from: freq, to: freq, at: t + i * 0.16, seconds: 0.18, gain: 0.2 });
        });
        this.sleigh(out, t, 4, 0.07);
        for (const at of [0.62, 0.9, 1.18]) {
          this.bellHit(out, t + at, 990, 0.5, 0.9);
        }
        break;
      case 'jingle': {
        // The opening of "Jingle Bells" (James Pierpont, 1857, public domain) on toy bells.
        const E = 659.25;
        const G = 783.99;
        const C = 523.25;
        const D = 587.33;
        const beat = 0.2;
        const tune: [number, number][] = [
          [E, 1], [E, 1], [E, 2], [E, 1], [E, 1], [E, 2], [E, 1], [G, 1], [C, 1.5], [D, 0.5], [E, 4],
        ];
        let at = t;
        for (const [freq, beats] of tune) {
          this.bellHit(out, at, freq, 0.34, Math.max(0.35, beats * beat * 1.4));
          this.tone(out, { type: 'triangle', from: freq / 2, to: freq / 2, at, seconds: beats * beat * 0.9, gain: 0.1 });
          at += beats * beat;
        }
        this.sleigh(out, t, 16, 0.06);
        this.sleigh(out, t + 2.1, 14, 0.06);
        break;
      }
      case 'sleigh':
        this.sleigh(out, t, 9, 0.14);
        break;
      case 'punch':
        this.thwack(out, t, 1);
        break;
      case 'combo':
        this.thwack(out, t, 0.8);
        this.thwack(out, t + 0.42, 0.8);
        this.thwack(out, t + 0.95, 1.25);
        break;
      case 'stumble':
        this.tone(out, { type: 'sine', from: 940, to: 210, at: t, seconds: 0.5, gain: 0.3, vibrato: 9 });
        this.tone(out, { type: 'triangle', from: 190, to: 120, at: t + 0.52, seconds: 0.4, gain: 0.4, vibrato: 16 });
        this.noiseBurst(out, { at: t + 0.52, seconds: 0.08, gain: 0.25, type: 'lowpass', freq: 500 });
        break;
      case 'cheer':
        this.crowd(out, t, 1.3, 0.3);
        break;
      case 'drumroll':
        for (let i = 0; i < 48; i += 1) {
          const at = t + i * 0.045;
          this.noiseBurst(out, { at, seconds: 0.04, gain: 0.1 + (i / 48) * 0.22, type: 'bandpass', freq: 1900 + (i % 2) * 500 });
        }
        this.noiseBurst(out, { at: t + 2.2, seconds: 0.35, gain: 0.3, type: 'highpass', freq: 5000 });
        this.tone(out, { type: 'sine', from: 150, to: 70, at: t + 2.2, seconds: 0.2, gain: 0.5 });
        break;
      case 'victory': {
        const notes = [523.25, 659.25, 783.99, 1046.5];
        notes.forEach((freq, i) => {
          this.tone(out, { type: 'square', from: freq, to: freq, at: t + i * 0.14, seconds: 0.16, gain: 0.13 });
          this.tone(out, { type: 'triangle', from: freq / 2, to: freq / 2, at: t + i * 0.14, seconds: 0.16, gain: 0.2 });
        });
        for (const freq of [523.25, 659.25, 783.99, 1046.5]) {
          this.tone(out, { type: 'triangle', from: freq, to: freq, at: t + 0.62, seconds: 1.3, gain: 0.13 });
        }
        this.sleigh(out, t + 0.62, 12, 0.1);
        this.crowd(out, t + 0.5, 2.5, 0.28);
        break;
      }
      case 'draw':
        this.bellHit(out, t, 784, 0.32, 1.1);
        this.bellHit(out, t + 0.45, 659.25, 0.32, 1.3);
        this.sleigh(out, t + 0.1, 8, 0.08);
        break;
      case 'no_result':
        this.tone(out, { type: 'triangle', from: 392, to: 392, at: t, seconds: 0.3, gain: 0.25 });
        this.tone(out, { type: 'triangle', from: 311, to: 294, at: t + 0.36, seconds: 0.6, gain: 0.25, vibrato: 5 });
        break;
    }
  }

  private envelope(out: AudioNode, at: number, seconds: number, gain: number, attack = 0.008): GainNode {
    const ctx = this.ctx as AudioContext;
    const amp = ctx.createGain();
    amp.gain.setValueAtTime(0.0001, at);
    amp.gain.linearRampToValueAtTime(gain, at + attack);
    amp.gain.exponentialRampToValueAtTime(0.0001, at + seconds);
    amp.connect(out);
    return amp;
  }

  private tone(
    out: AudioNode,
    o: { type: OscillatorType; from: number; to: number; at: number; seconds: number; gain: number; vibrato?: number },
  ) {
    const ctx = this.ctx as AudioContext;
    const osc = ctx.createOscillator();
    osc.type = o.type;
    osc.frequency.setValueAtTime(o.from, o.at);
    if (o.to !== o.from) {
      osc.frequency.exponentialRampToValueAtTime(o.to, o.at + o.seconds);
    }
    if (o.vibrato) {
      const wobble = ctx.createOscillator();
      const depth = ctx.createGain();
      wobble.frequency.value = o.vibrato;
      depth.gain.value = o.from * 0.03;
      wobble.connect(depth);
      depth.connect(osc.frequency);
      wobble.start(o.at);
      wobble.stop(o.at + o.seconds + 0.05);
    }
    osc.connect(this.envelope(out, o.at, o.seconds, o.gain));
    osc.start(o.at);
    osc.stop(o.at + o.seconds + 0.05);
  }

  private noiseBurst(
    out: AudioNode,
    o: { at: number; seconds: number; gain: number; type: BiquadFilterType; freq: number; q?: number },
  ) {
    const ctx = this.ctx as AudioContext;
    if (!this.noise) {
      const buffer = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate);
      const data = buffer.getChannelData(0);
      for (let i = 0; i < data.length; i += 1) {
        data[i] = Math.random() * 2 - 1;
      }
      this.noise = buffer;
    }
    const source = ctx.createBufferSource();
    source.buffer = this.noise;
    source.loop = true;
    const filter = ctx.createBiquadFilter();
    filter.type = o.type;
    filter.frequency.value = o.freq;
    filter.Q.value = o.q ?? 1;
    source.connect(filter);
    filter.connect(this.envelope(out, o.at, o.seconds, o.gain));
    source.start(o.at, Math.random() * 0.5);
    source.stop(o.at + o.seconds + 0.05);
  }

  /** A struck bell: a few partials that are not in tune with each other. */
  private bellHit(out: AudioNode, at: number, freq: number, gain: number, seconds: number) {
    const partials: [number, number][] = [[1, 1], [2.01, 0.6], [2.76, 0.45], [4.07, 0.3], [5.4, 0.18]];
    for (const [ratio, level] of partials) {
      this.tone(out, { type: 'sine', from: freq * ratio, to: freq * ratio, at, seconds: seconds / Math.sqrt(ratio), gain: gain * level * 0.4 });
    }
    this.noiseBurst(out, { at, seconds: 0.03, gain: gain * 0.3, type: 'highpass', freq: 3000 });
  }

  private sleigh(out: AudioNode, at: number, shakes: number, gain: number) {
    for (let i = 0; i < shakes; i += 1) {
      const when = at + i * 0.13 + (i % 2) * 0.02;
      this.noiseBurst(out, { at: when, seconds: 0.09, gain, type: 'bandpass', freq: 7200, q: 6 });
      this.tone(out, { type: 'sine', from: 3300 + (i % 3) * 420, to: 3300 + (i % 3) * 420, at: when, seconds: 0.11, gain: gain * 0.5 });
    }
  }

  /** A cartoon punch: a soft thump with a bright slap on top. */
  private thwack(out: AudioNode, at: number, weight: number) {
    this.tone(out, { type: 'sine', from: 210 * weight, to: 55, at, seconds: 0.16, gain: 0.6 });
    this.noiseBurst(out, { at, seconds: 0.07, gain: 0.4, type: 'bandpass', freq: 1400, q: 0.8 });
    this.tone(out, { type: 'square', from: 620, to: 180, at, seconds: 0.07, gain: 0.08 });
  }

  private crowd(out: AudioNode, at: number, seconds: number, gain: number) {
    const ctx = this.ctx as AudioContext;
    const swell = ctx.createGain();
    swell.gain.setValueAtTime(0.0001, at);
    swell.gain.linearRampToValueAtTime(1, at + seconds * 0.3);
    swell.gain.exponentialRampToValueAtTime(0.0001, at + seconds);
    swell.connect(out);
    this.noiseBurst(swell, { at, seconds, gain, type: 'bandpass', freq: 1100, q: 0.7 });
    this.noiseBurst(swell, { at, seconds, gain: gain * 0.6, type: 'bandpass', freq: 2600, q: 1.2 });
    for (let i = 0; i < 5; i += 1) {
      const when = at + 0.1 + i * (seconds / 7);
      const base = 620 + ((i * 173) % 400);
      this.tone(out, { type: 'sine', from: base, to: base * 1.5, at: when, seconds: 0.28, gain: gain * 0.16, vibrato: 7 });
    }
  }
}

export const audio = new AudioEngine();
