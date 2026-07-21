# Deploy quickstart — copy-paste command sheet

Terse, in-order commands to stand up the Coverage server on a fresh Ubuntu 24.04 VPS behind
Caddy HTTPS. This is the *what to paste*; see **`docs/SERVER_DEPLOY.md`** for the *why* behind
each step. The server is pure-Python **stdlib** (no `pip`), stores one **SQLite file**, binds
`127.0.0.1:8765`, and Caddy terminates TLS in front of it.

Replace the two placeholders everywhere below:
- `<DOMAIN>` — e.g. `coverage.yourco.com`
- `<VM_IP>` — the VPS public IP, e.g. `203.0.113.10`

---

## 1. DNS A record (do first — let it propagate)

```
<DOMAIN>   A   <VM_IP>
```
```bash
dig +short <DOMAIN>          # must print <VM_IP> before Caddy can issue a cert
```

## 2. Create the VPS + firewall

Smallest Ubuntu 24.04 LTS instance (1 vCPU / 1–2 GB), your SSH key attached. Open inbound:

```
22 (SSH)   80 (HTTP, cert challenge only)   443 (HTTPS)
# Do NOT open 8765 — the Python server stays localhost-only.
```
```bash
ssh root@<VM_IP>             # rest of this sheet runs on the VM as root
```

## 3. Get the code to /opt/coverage

```bash
git clone https://github.com/isaimeraz27/coverage-tracker.git /opt/coverage
# web/dist/ is GITIGNORED — clone alone won't include it. Build it (needs Node) or copy a
# prebuilt web/dist/ from your Mac:
cd /opt/coverage/web && npm install && npm run build && cd /opt/coverage
apt update && apt install -y python3     # stdlib-only server; no pip install
```
The agent `.exe` for `/download/agent.exe` is built on Windows (see **`docs/AGENT_EXE_BUILD.md`**)
and copied to `/opt/coverage/dist/coverage-agent.exe`. Until it's there, enrollment downloads 404;
the dashboard/consent flow works without it.

## 4. Service user + systemd unit

```bash
useradd --system --home /opt/coverage --shell /usr/sbin/nologin coverage || true
mkdir -p /opt/coverage/data
chown -R coverage:coverage /opt/coverage

cat > /etc/systemd/system/coverage.service <<'EOF'
[Unit]
Description=Coverage activity dashboard + ingest server
After=network.target

[Service]
Type=simple
User=coverage
WorkingDirectory=/opt/coverage
Environment=PORT=8765
Environment=TRACKER_DB=/opt/coverage/data/tracker.db
# Environment=TRACKER_SCREENSHOTS_HOST_ENCRYPTED=1   # ONLY uncomment after the disk is OS-encrypted + legal sign-off (see below)
ExecStart=/usr/bin/python3 /opt/coverage/server/run.py
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ReadWritePaths=/opt/coverage/data

[Install]
WantedBy=multi-user.target
EOF
```
The commented-out `TRACKER_SCREENSHOTS_HOST_ENCRYPTED` line is deliberate: the server **refuses
to capture or store screenshots unless this env is set**, so screenshots stay OFF until you
deliberately attest the host is encrypted (governance gate at the end of this sheet). Leave it
commented for now.

## 5. Start + enable, health check

```bash
systemctl daemon-reload
systemctl enable --now coverage
systemctl status coverage          # active (running)
curl -s localhost:8765/healthz     # -> {"ok": true}
```

## 6. Caddy — automatic HTTPS

```bash
apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | tee /etc/apt/sources.list.d/caddy-stable.list
apt update && apt install -y caddy

cat > /etc/caddy/Caddyfile <<'EOF'
<DOMAIN> {
    reverse_proxy 127.0.0.1:8765 {
        header_up X-Forwarded-Proto https
    }
}
EOF
# edit /etc/caddy/Caddyfile and replace <DOMAIN> with the real host, then:
systemctl reload caddy
```
```bash
curl -s https://<DOMAIN>/healthz   # from your Mac: {"ok": true}, valid cert, no warning
```
Open `https://<DOMAIN>` → the **Setup** page (no admin yet) → do first-run admin setup.

## 7. Nightly SQLite backup (don't skip — it's the consent + activity record)

```bash
apt install -y sqlite3
cat > /etc/cron.daily/coverage-backup <<'EOF'
#!/bin/sh
set -e
mkdir -p /opt/coverage/backups
STAMP=$(date +%Y%m%d)
sqlite3 /opt/coverage/data/tracker.db ".backup '/opt/coverage/backups/tracker-$STAMP.db'"
find /opt/coverage/backups -name 'tracker-*.db' -mtime +30 -delete
EOF
chmod +x /etc/cron.daily/coverage-backup
```
For real durability also sync `/opt/coverage/backups` off-box (provider snapshots / `rclone`).

## 8. Update procedure

```bash
cd /opt/coverage && git pull                 # (or rsync the new tree)
cd web && npm run build && cd ..             # rebuild dashboard if web/ changed (dist is gitignored)
systemctl restart coverage                   # schema migrations run automatically on startup
```
Rebuild + recopy `dist/coverage-agent.exe` only when `agent/`, `shared/contracts.py`, or
`scripts/run_agent.py` changed (see `docs/AGENT_EXE_BUILD.md`).

**Logs:** `journalctl -u coverage -f` (server) · `journalctl -u caddy -f` (TLS/proxy).

---

## Before you enable screenshots (governance gate)

Screenshots ship **OFF**. The server will not capture or store any image until the host is
attested encrypted via `TRACKER_SCREENSHOTS_HOST_ENCRYPTED=1`. Work through this gate first:

- [ ] Host root/data volume is **OS-encrypted** (LUKS on Linux) — at-rest requirement
- [ ] **Legal sign-off** on screenshot capture (Colombia Ley 1581 + US); update the disclosure
      text in Settings (it auto-versions) to explicitly mention screenshots
- [ ] **Real-laptop capture check:** `coverage-agent.exe --selftest-screenshot`
      (test multi-monitor / 125–150% DPI)
- [ ] **Rebuild + redeploy the agent exe** (screenshots ship OFF by default)
- [ ] **Then:** uncomment `TRACKER_SCREENSHOTS_HOST_ENCRYPTED=1` in the unit,
      `systemctl restart coverage`, and enable the per-category policy in **Settings → Screenshots**

> If "Smart screenshots" is toggled on in Settings while the host isn't attested, the dashboard
> shows a red **"capture blocked"** banner and nothing is captured — the setting saves, but the
> server keeps capture OFF until the env attestation is in place.
