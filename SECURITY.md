# Security Policy

## Supported Versions

Latest code on `main` receives security fixes.

## Reporting a Vulnerability

Please report security issues privately through GitHub Security Advisories rather than opening a public issue. Include:
- Affected component/endpoint
- Steps to reproduce or minimal proof of concept
- Expected impact

## Security Boundaries & Hardening

- **Secrets stay server-side:** LLM, remote STT, and remote TTS keys are encrypted with Fernet in SQLite (`secrets` table, key in `VOXPILOT_SECRET_KEY` or `<data_dir>/.voxpilot.key`) and never returned by APIs or bundled into frontend assets.
- **SSRF protection:** `fetch_page` validates scheme (`http`/`https`), hostnames, and async-resolved IPs on every redirect hop (blocks loopback, RFC1918, link-local, multicast, unspecified, reserved, and `.local`/`.internal`).
- **Upload & payload limits:** `.voxpersona` imports capped at 25 MB (HTTP 413); image attachments capped at 4 images / 4 MB each / 8 MB total with magic-byte checks; remote TTS responses capped at 20 MB.
- **Ephemeral live frames:** Screen/camera frames stay in session RAM (30 s TTL), clear on conversation/model change, and are never persisted unless pinned.
- **Engine installer:** Catalog HTTPS allowlist only (`huggingface.co`, `github.com`), HTTPS-only redirect checks, SHA-256 verification, path containment under `models_dir`, no `pip`/shell execution.
- **Access control:** Empty `VOXPILOT_ACCESS_TOKEN` is intended for local/loopback dev only. Always set a strong token before exposing VoxPilot over LAN/Tailscale/Internet. Scrub `?token=` query params in reverse-proxy access logs when WebSocket auth is enabled.
