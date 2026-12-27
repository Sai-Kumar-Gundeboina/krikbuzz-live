# Cloudflare production deployment

Public application: [krikbuzz.saikumargundeboina.com](https://krikbuzz.saikumargundeboina.com)

```mermaid
flowchart LR
  Fan[Browser or API client] -->|HTTPS / WSS| CF[Cloudflare]
  CF -->|Named tunnel| Connector[cloudflared on EC2]
  Connector -->|Loopback port 8000| FastAPI[FastAPI and React assets]
  FastAPI --> DB[(Persistent SQLite volume)]
```

The instance runs Amazon Linux 2023 in the AWS Mumbai region (`ap-south-1`). The `krikbuzz-live` Docker container publishes port 8000 only on loopback. The frontend production files are mounted read-only into `/app/frontend/dist`; FastAPI serves those assets alongside REST and WebSocket endpoints. A named Docker volume, `krikbuzz-data`, persists SQLite and the generated JWT secret.

The remotely managed `krikbuzz-live` Cloudflare Tunnel maps the public hostname to `http://127.0.0.1:8000`. The proxied CNAME points to the tunnel, and `cloudflared` runs as a systemd service. This supports HTTPS and WSS without a public inbound application port. The zone has a configuration rule allowing API and WebSocket clients by disabling Browser Integrity Check for `/api/*` and `/ws` on this hostname. Other Cloudflare routes retain their configured settings.

See [Cloudflare Tunnel documentation](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/) and [configuration rules](https://developers.cloudflare.com/rules/configuration-rules/settings/#browser-integrity-check).

## Update the deployment

Build the React app locally from the repository root:

```powershell
npm --prefix frontend run build
```

Upload the new `frontend/dist` to the existing EC2 Git checkout using your SSH key. Use the same-origin build configuration (`VITE_API_URL` empty). On EC2, pull the desired Git branch and rebuild the Python image when backend code changes:

```bash
cd ~/krikbuzz-live
git pull --ff-only
sudo docker build -t krikbuzz-backend backend
```

Recreate the Docker container with the same environment file and named volume. Preserve the volume when replacing a container so existing matches and users survive. The following command is the production container configuration:

```bash
sudo docker run -d --name krikbuzz-live --restart always --memory 384m --memory-swap 384m \
  --env-file .env -e DATABASE_PATH=/app/data/krikbuzz.sqlite3 \
  -p 127.0.0.1:8000:8000 \
  -v krikbuzz-data:/app/data \
  -v "$PWD/frontend/dist:/app/frontend/dist:ro" krikbuzz-backend
```

Stop and rename or remove the previous service container before running the replacement; keep the database volume. Verify the local health endpoint and the public URL after each update.

```bash
curl http://127.0.0.1:8000/api/health
sudo systemctl is-active cloudflared
```

## Replay and automatic recovery

The browser fetches history in 250-delivery pages with `GET /api/matches/demo/balls?since=...&until=...&limit=250`. The API supports page sizes up to 500. Omitting `limit` returns the original full JSON history, streamed from 200-delivery database pages. WebSocket replay uses the same bounded reads and sends a `replay_complete` event before queued live deliveries.

On the 1 GiB EC2 host, apply the recovery configuration after creating the container:

```bash
bash deploy/cloudflare/install-recovery.sh
```

This caps backend memory at 384 MiB, enables Docker and cloudflared at boot, and restarts the container automatically after a process exit or three failed health probes. The persistent Linux OOM recovery setting reboots the VM after a global memory panic as a last resort. The Docker volume provides durable database storage across restarts.

```bash
sudo docker stats --no-stream krikbuzz-live
sudo systemctl list-timers krikbuzz-backend-health.timer
sudo journalctl -u krikbuzz-backend-health.service -n 20 --no-pager
sudo journalctl -k -b -1 | grep -Ei 'oom|out of memory|killed process'
```

An EC2 reboot keeps its assigned public IPv4 address. A stop/start may assign another address, but the named Cloudflare Tunnel connects from `cloudflared` to Cloudflare and uses its persistent tunnel ID, so the public application hostname continues to work after reconnection.

To run the public 50-client fan-out and reconnect verification from the project workspace:

```powershell
.\.venv\Scripts\python.exe -m backend.tests.load_ws --url https://krikbuzz.saikumargundeboina.com
```
