# Thunderdome Frontend

React, TypeScript, and Vite web interface for Thunderdome.

Run npm only through `scripts/dev/npm` from the repository root so caches stay inside this checkout.

## Install

```bash
scripts/dev/npm --prefix frontend install
```

## Run dev server

Proxies `/api` to `http://127.0.0.1:8000` by default. Set `VITE_API_TARGET` to point at another backend URL.

```bash
scripts/dev/npm --prefix frontend run dev
```

To run with the local sample responses in `contracts/examples/` without a backend (shows a permanent `Sample data` banner on every page):

```bash
VITE_USE_SAMPLES=1 scripts/dev/npm --prefix frontend run dev
```

## Test and type check

```bash
scripts/dev/npm --prefix frontend test
scripts/dev/npm --prefix frontend run typecheck
```

## Build

Type checks the project and writes production files to `frontend/dist`.

```bash
scripts/dev/npm --prefix frontend run build
```

## The Ugly Sweater Showdown look

The ring, the characters and the knit patterns are pixel art that is drawn by code. Nothing is traced or downloaded.

- `art/build.mjs` paints every sprite sheet and tile with plain Node (no packages) and writes PNG files to `src/assets/arena/`. Run it again after changing anything in `art/`:

  ```bash
  node art/build.mjs
  ```

- `src/lib/arenaDirector.ts` decides what the three characters do. It is a pure function of the fight and its visible events, and it has unit tests. A big punch with an EDIT tag is a file edit, a stumble is a failed test run of that fighter, and a winner only ever comes from the recorded decision.
- `src/lib/choreography.ts` is the sparring the fighters do for show between recorded events. It is a pure function of the fight ID and a clock, it reads no event, and its tests prove that both corners get the same attacks, defences and time on the front foot. It never uses a pose that carries meaning and it makes no sound. A recorded event always plays on top of it.
- Each key pose in `art/lib/poses.mjs` is followed by a blended in-between frame (`TWEEN` in `art/build.mjs`), and the stage moves the characters by screen pixels, so motion is smooth.
- `src/components/arena/ArenaStage.tsx` draws the ring on one canvas. `src/lib/ticker.ts` is the only animation loop, and it stops while the tab is hidden.
- `/preview` shows every ring state with made-up data. It calls no API and is linked from the Promoter's Office only.

### Snow

`src/lib/snow.ts` holds the rules (how a drift grows, how it is pushed, how much snow a window gets) and `src/components/snow/` draws them. Flakes and the drift lie behind the page panels; only thin caps on the top edges of panels are drawn in front. "Pause snow" and "Shovel the snow" are in the header. Nothing about the snow is stored.

### Sound

Music and sound effects start when a visitor enters an arena: by starting a fight, opening a replay or opening the demonstration at `/preview`. That click is what lets the browser play sound. On an arena page that was opened directly there was no click yet, so an "Enable Sound" button appears, and any other click or key press on the page works too. A visitor who switched music or effects off in the header stays without them on every visit. The site works the same without sound.

- Sound effects are made in the browser with Web Audio in `src/lib/audio.ts`. They are original and add no files. The pre-fight jingle is the opening of "Jingle Bells" (James Pierpont, 1857, public domain). Each one follows a real event, with the same rules as the ring animation.
- The music is downloaded only when it starts. One player loops the whole track until the visitor switches it off or leaves. Changing pages, fight stages and hidden tabs never stop or restart it, and switching it on again goes on from the same place.
- The track is not in Git. Download it from its Pixabay page (below), then install it. The script accepts only the approved file, and `scripts/dev/make-release.sh` refuses to build without it. Without the track everything else works, and the music control says that it could not be loaded.

  ```bash
  scripts/dev/install-music.sh ~/Downloads/freegroove-christmas-snowball-fight-loop-125954.mp3
  ```

- The visitor's own choices for music, sound effects and volume are kept in `localStorage` under `thunderdome.audio.v2`. A switch that was never touched is saved as `null`. An "off" in the older `v1` format is ignored, because that format also wrote "off" for untouched switches. That is the only thing the site stores in the browser.

### Third-party assets and licences

| Asset | Source | Licence |
| --- | --- | --- |
| Jersey 15 font (`@fontsource/jersey-15` 6.0.1, latin, weight 400) | Fontsource, font by Sarah Cadigan-Fried | SIL Open Font License 1.1 |
| "Christmas Snowball Fight (loop)" by FreeGroove, 56 seconds, `public/audio/christmas-snowball-fight-loop.mp3` (not in Git) | [Pixabay, track 125954](https://pixabay.com/music/christmas-christmas-snowball-fight-loop-125954/) | [Pixabay Content License](https://pixabay.com/service/license-summary/) |

The Pixabay terms, read on December 31, 2026 (last updated October 20, 2026), allow commercial and other use without credit. They forbid sharing the track on its own in its original form. Here it only plays as background to the site, and that is why the file stays out of the public repository.
