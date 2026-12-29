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
