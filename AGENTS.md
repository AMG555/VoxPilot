# AGENTS.md — VoxPilot

Self-hosted real-time voice + chat agent. FastAPI/aiosqlite backend (`backend/`), React 19 + Redux Toolkit PWA (`frontend/`), single binary/JSON WebSocket at `/ws` carries PCM audio.

Read `SPEC.md` (contracts, WS frame formats, module boundaries), `spec/capability-map.md`, `tasks/todo.md` (per-task acceptance criteria) before changing behavior. Docs are the spec; verify claims against code.

Remote repository: `https://github.com/AMG555/VoxPilot` (branch `main`).

## Commands

Backend — always run from `backend/` (venv already exists; Python 3.13):

```powershell
.\.venv\Scripts\python.exe -m pytest -q          # 36 tests
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app          # strict, 27 files
```

Frontend — from `frontend/`:

```powershell
npm run typecheck    # tsc --noEmit
npm run lint         # eslint .
npm test             # vitest run (frontend/src/tests)
npm run build        # tsc -b && vite build
```

All of the above pass on a clean checkout. Run backend tests from `backend/`, not the repo root: `pytest` config lives in `backend/pyproject.toml`, so from the root it loses `testpaths` and `asyncio_mode = "auto"` (rootdir becomes `VoxPilot`, mode becomes STRICT, async tests break).

Dev servers: `.\run.ps1` (Windows) / `./run.sh` starts uvicorn on :8000 and Vite on :5173. In dev, Vite proxies `/api` and `/ws` to `127.0.0.1:8000`, so no `VITE_*` vars are needed; `VITE_API_URL` / `VITE_WS_URL` exist only for split-origin deployments.

## Layout notes

- `backend/app/main.py` — `create_app()`; also serves `frontend/dist` at `/` when that directory exists (catch-all SPA route). A stale `frontend/dist` shadows UI changes when you only run the backend: `npm run build` after frontend edits.
- `backend/app/services/` — `hardware.py` (tier probe), `vad.py`, `stt.py`, `tts/`, `search.py`, `text_normalizer.py`, `orchestrator.py`, `voice_profiles.py`.
- `frontend/src/app/api.ts` (RTK Query) and `audio/wsClient.ts` mirror the WebSocket contract. Binary frame tags `0x01` (client PCM16) / `0x02` (server PCM) are defined in **both** `backend/app/routers/ws.py` and `frontend/src/audio/wsClient.ts` — change them together.
- `frontend/src/tests/setup.ts` stubs `HTMLCanvasElement.getContext` (jsdom lacks 2D context) because of `FluidOrbCanvas`.
- Docker: `backend/Dockerfile` is multi-stage (builds the PWA, runs `pip install -e ".[speech]"`, data volume `/data`); `docker-compose.yml` adds SearXNG and Caddy HTTPS (`deploy/Caddyfile`, `deploy/searxng/settings.yml`). Phones need HTTPS for `getUserMedia`.

## Operational gotchas

- **`.env` is resolved relative to CWD** (`Settings`, `env_file=".env"`). `run.ps1` now loads root `.env` keys into the backend process environment when `backend/.env` does not exist, keeping `backend/data` CWD stable. Docker reads the root `.env` via `env_file:`.
- Default `VOXPILOT_DATA_DIR=./data` is also CWD-relative → `backend/data/voxpilot.db` (SQLite WAL) and `backend/data/voices/<id>/ref.wav`. `data/` and `verify/` are gitignored.
- Optional speech/cloning extras (`.[speech]`, `.[cloning]`) are **not** installed in `backend/.venv`. Tests pass without them because engine imports are lazy; missing engines surface as `STTUnavailableError` / `TTSEngineUnavailableError` and a client `notice`/`error` event. SPEC requires asking before pulling multi-GB weights (`chatterbox-turbo`, `qwen3-tts`, `large-v3-turbo`) — never install them unprompted.
- Access control: empty `VOXPILOT_ACCESS_TOKEN` = open. When set, REST requires `Authorization: Bearer <token>` or `x-access-token`; the WS client appends `?token=`. `/api/system/health` stays open.
- In tests use `create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)`; `probe_gpu=False` avoids shelling out to `nvidia-smi` (see `hardware._detect_nvidia_smi`).
- Hardware tiers gate defaults: `tier_3_pro` (4 GB VRAM) deliberately keeps STT on CPU `int8` so cloned TTS fits in VRAM — don't "fix" that into a CUDA STT default. (Actual tiers in `hardware.py`: `tier_1_minimal`, `tier_2_standard`, `tier_3_pro`, `tier_4_enterprise`.)
- V3 Slice 2 live screen/camera share strictly requires `supports_vision === true` (blocks both `false` and `null`). Live frames live only in session RAM (30 s TTL, `set_live_frame`/`clear_live_frame`, `ephemeral_frames`) and never persist to SQLite unless pinned. DB `user_version` is now `4` (`conversations.system_prompt`).

## Constraints (from SPEC.md §8)

- 100% clean-room identity: no third-party assistant/product brand names in code, comments, UI copy, config or docs.
- Voice cloning happens only in VoxForge. VoxPilot imports `.voxpersona` bundles and must never require a live VoxForge process or add in-app mic cloning.
- LLM keys and tokens stay server-side (`config.py` / `.env`); never bundle them into the frontend build.
- `fetch_page` must pass SSRF validation before any network request (blocks loopback, link-local, RFC1918, metadata IPs, non-HTTP(S) schemes).
- Frontend state is Redux Toolkit + RTK Query only — no other state library or local React state management pattern.
- Propagate errors: log plus an explicit `error`/`notice` event or structured HTTP error; never swallow silently.
- End-to-end checks use the `/verify` skill and save screenshots to `verify/step-*.png`.
