#!/usr/bin/env bash
set -euo pipefail

# Leave RAM for Linux, SSH, Docker and cloudflared on the 1 GiB EC2 instance.
sudo docker inspect krikbuzz-live >/dev/null
sudo docker update --memory 384m --memory-swap 384m --restart always krikbuzz-live
sudo systemctl enable --now docker.service cloudflared.service

sudo tee /usr/local/sbin/krikbuzz-backend-health >/dev/null <<'WATCHDOG'
#!/usr/bin/env bash
set -euo pipefail

container=$(docker inspect --format '{{.Id}}' krikbuzz-live 2>/dev/null) || exit 0
running() {
  [[ "$(docker inspect --format '{{.State.Status}}' "$container" 2>/dev/null)" == running ]]
}

# A stopped, replaced or restarting container is handled by Docker or deployment.
for attempt in 1 2 3; do
  running || exit 0
  if curl --fail --silent --max-time 5 http://127.0.0.1:8000/api/health >/dev/null; then
    exit 0
  fi
  if [[ "$attempt" != 3 ]]; then sleep 5; fi
done

running || exit 0
[[ "$(docker inspect --format '{{.Id}}' krikbuzz-live 2>/dev/null)" == "$container" ]] || exit 0
echo 'Krikbuzz backend failed three health probes; restarting the container.'
docker restart --time 10 "$container" >/dev/null
WATCHDOG
sudo chmod 755 /usr/local/sbin/krikbuzz-backend-health

sudo tee /etc/systemd/system/krikbuzz-backend-health.service >/dev/null <<'SERVICE'
[Unit]
Description=Recover an unresponsive Krikbuzz backend
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/krikbuzz-backend-health
TimeoutStartSec=45s
SERVICE

sudo tee /etc/systemd/system/krikbuzz-backend-health.timer >/dev/null <<'TIMER'
[Unit]
Description=Periodically check Krikbuzz backend health

[Timer]
OnBootSec=60s
OnUnitInactiveSec=30s
AccuracySec=5s

[Install]
WantedBy=timers.target
TIMER

sudo systemctl daemon-reload
sudo systemctl enable --now krikbuzz-backend-health.timer
sudo systemctl start krikbuzz-backend-health.service

# Last resort: restart the VM after global OOM, rather than leaving it wedged.
# A container-scoped OOM still uses Docker's restart policy (value 1, never 2).
sudo tee /etc/sysctl.d/99-krikbuzz-recovery.conf >/dev/null <<'SYSCTL'
vm.panic_on_oom = 1
kernel.panic = 15
SYSCTL
sudo sysctl -p /etc/sysctl.d/99-krikbuzz-recovery.conf
