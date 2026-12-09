# ViceClip-Studio — Dual Delivery Execution Tasks (Cloud SaaS + 1-Click Local PC)

- [x] Tier 1+2 Autopilot Pro Edit & Sanctioned YouTube Auth (`cookies.txt` / explicit browser) verified cleanly.
- [x] Task A: Backend cloud readiness — `CORS_ORIGINS`, `WORKER_MODE`, optional `WORKER_ACCESS_TOKEN` middleware, `SystemStatus.worker_mode`/`auth_required`, safe CPU-only `ffmpeg`/`whisper` fallback handling (`backend/app/config.py`, `backend/app/db/models.py`, `backend/app/main.py`, `backend/app/api/system.py`, `.env.example`)
  - Gate: Unit tests verifying open local mode + protected cloud `X-Worker-Token` `401`/allow + `CORS_ORIGINS`.
- [x] Task B: Frontend runtime Worker URL switcher (`?worker=` + `localStorage` + `X-Worker-Token` + dynamic SSE reconnect) + connection test in `SettingsModal.tsx` + onboarding Connect Worker / Local Setup banner when `Worker offline` (`frontend/src/lib/workerConfig.ts`, `frontend/src/lib/api.ts`, `frontend/src/lib/sse.ts`, `frontend/src/hooks/useTelemetry.ts`, `frontend/src/components/SettingsModal.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/app/page.tsx`)
  - Gate: `tsc --noEmit` & `npm --prefix frontend run build` pass with 0 errors.
- [x] Task C: Cloud deploy & container packaging — `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `.dockerignore`, `deploy/modal_app.py`, `render.yaml`, `DEPLOY.md`
  - Gate: Python `compileall` on `deploy/modal_app.py` + Docker/Compose YAML syntax validation.
- [x] Task D: Universal 1-click PC installers & portable packager — upgrade `setup.bat`, `setup.ps1`, `start.bat` (winget auto-install, CPU-laptop `.env` fallback, Next.js build, desktop shortcut), create `setup.sh`, `start.sh`, `scripts/build_portable.ps1`, update `.gitattributes` LF rules & `README.md`
  - Gate: PowerShell parser syntax check (`PSParser`) on `.ps1`, POSIX `sh -n` / clean LF validation on `.sh`, plus full backend + frontend test/smoke/API verification suite.
