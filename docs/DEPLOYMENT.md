# Deployment and environment guide

## Local setup
```bash
uv sync
cp .env.example .env
uv run python -m copilot.auth   # prints STAFF_PASSWORD_HASH
uv run pytest -q
```

Required `.env` values for live use:
- `GOOGLE_API_KEY`
- `MODEL` (for example `google_genai:gemini-3.1-flash-lite`)
- `STORE_TODAY` (default `2026-12-21`)
- `REQUESTS_PER_MINUTE` (free-tier client limit)
- `STAFF_USERNAME`
- `STAFF_PASSWORD_HASH`

Optional values: `QUICKBASKET_DB` (default `var/quickbasket.db`), `QUICKBASKET_LOG` (default `logs/copilot.jsonl`), `API_*` limits, `CORS_ORIGINS`, and `LANGSMITH_*` tracing settings.

## Streamlit
```bash
uv run streamlit run copilot/streamlit_app.py
```
The repository root `streamlit_app.py` is also a valid Streamlit Cloud entrypoint.

Deployment notes:
- Set the same environment variables in the hosting provider's secret manager; never commit `.env`.
- On Streamlit Community Cloud, paste every required value into **Settings → Secrets** (TOML format). The console copies top-level string/number secrets into the environment at startup, so login and model config work without a `.env` file. At minimum set `STAFF_USERNAME`, `STAFF_PASSWORD_HASH`, `GOOGLE_API_KEY`, `MODEL`, `STORE_TODAY`, and `REQUESTS_PER_MINUTE`.
- Local SQLite at `var/quickbasket.db` must be on a persistent volume for data to survive redeploys. Streamlit Community Cloud filesystems are ephemeral, so records can reset on restart/redeploy.
- The console fails closed if SQLite or the checkpointer cannot initialize.
- One Streamlit instance is supported. Multi-instance deployment needs a managed database and explicit approval.
- Authentication is a single shared staff account from `STAFF_USERNAME`/`STAFF_PASSWORD_HASH`. MFA, SSO/OIDC, per-person accounts, and password recovery are not implemented; put an identity-aware proxy in front of the app if those are required.
- Serve the app and API only behind HTTPS/TLS (for example a reverse proxy such as Caddy, nginx, or a managed platform). The application itself does not terminate TLS.
- Anonymous `/chat` threads are bound to a hash of the caller's host and user agent. Behind a reverse proxy, enable proxy headers (for example `uvicorn --proxy-headers --forwarded-allow-ips=<proxy>` or the platform's equivalent) so `request.client.host` is the real client; otherwise all clients behind the proxy share one fingerprint.
- SQLite has no built-in multi-worker coordination or remote replication. Back up `var/` and use a managed database before running more than one instance or worker.
- `.streamlit/config.toml` sets the theme and XSRF protection and disables usage stats.

## FastAPI
```bash
uv run uvicorn copilot.api:create_app --factory --host 0.0.0.0 --port 8000
# or: uv run uvicorn copilot.api:app --host 0.0.0.0 --port 8000
```
- OpenAPI docs: `/docs`, `/openapi.json`.
- Staff auth: `POST /auth/login`, then send `Authorization: Bearer <token>` or `X-Staff-Token`.
- Configure `CORS_ORIGINS` only when a separate browser frontend must call the API.
- Use a reverse proxy with TLS in production; the app does not terminate TLS itself.
- The same SQLite database stores application records and LangGraph checkpoints. Use one worker process with SQLite. For multiple workers/instances, migrate to a managed database with approval.
- Health check: `GET /health`.

## CLI
```bash
uv run python -m copilot.cli chat
uv run python -m copilot.cli triage "message"
uv run python -m copilot.cli logs
uv run python -m copilot.cli logs --last 20
```

## CI
`.github/workflows/ci.yml` runs on every push and pull request with Python 3.13 and uv:
1. `uv lock --check`
2. `uv sync --locked`
3. `uv run pytest -q`
4. `uv run python -m compileall -q copilot evals tests`

No repository secrets are required; automated tests never call a real model.

## Optional tracing
Set `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, and optionally `LANGSMITH_PROJECT`. Leave tracing off in CI and ordinary local runs. Traces are stored online by LangSmith; use fictional data only.

## Secrets checklist
- `.env` and `.env.*` (except `.env.example`) are git-ignored.
- `var/`, `logs/`, `.venv/`, and caches are git-ignored.
- Never log API keys, bearer tokens, or raw personal data; logs and stored records are masked.
- If a key ever reaches Git, revoke it at the provider and create a new one.
