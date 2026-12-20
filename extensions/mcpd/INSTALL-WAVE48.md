# Quanty mcpd — live install on Host 1 (Wave 48A)

Upstream: https://github.com/milind-soni/mcpd (MIT, commit `78e100794f4634768d4d44cb69483fe4c7c5c719`).
Vendored here unchanged except this file, `README-QUANTY.md`, and `quanty-mcpd.service`.

## Runtime facts (verified from upstream source)

- Zero npm dependencies; Node >= 20. Host 1 uses `/usr/bin/node` (v24.22.3).
- `src/daemon.js` hard-codes `http.listen(cfg.port, "127.0.0.1")` — it cannot bind a public interface.
- Default port is `11431` (`src/config.js: DEFAULT_PORT`).
- Idle sleep is built in: `src/server.js: DEFAULT_IDLE_MS = 5 * 60 * 1000`. Each spawned MCP
  child is SIGTERMed after 5 idle minutes and lazily respawned on the next call.
- Config lives at `$MCPD_HOME/config.json`; log at `$MCPD_HOME/mcpd.log`.
  On Host 1 `MCPD_HOME=/opt/quanty-mcpd/state`.
- Endpoints: `GET /` dashboard, `GET /api/status` JSON, `POST /api/shutdown`,
  `POST /servers/<name>/mcp` (streamable HTTP MCP), `POST /api/servers/<name>/stop`.

## Deployed layout (Host 1, user ubuntu)

```
/opt/quanty-mcpd/
  LICENSE  package.json  README.md  README-QUANTY.md  INSTALL-WAVE48.md
  src/            (cli.js config.js daemon.js dashboard.js server.js)
  state/config.json   {"port":11431,"servers":{...}}
/etc/systemd/system/quanty-mcpd.service
```

## Install / update procedure (already executed in Wave 48A)

```bash
# from the repo root on the workstation
tar -czf mcpd.tgz -C extensions --exclude='*.md' mcpd   # or stage a clean mcpd/ folder
scp -i ~/.ssh/quantzing_oci_ed25519 mcpd.tgz ubuntu@130.210.86.242:/tmp/quanty-mcpd.tgz
ssh -i ~/.ssh/quantzing_oci_ed25519 ubuntu@130.210.86.242 'bash -s' <<'REMOTE'
set -euo pipefail
sudo mkdir -p /opt/quanty-mcpd/state
sudo chown -R ubuntu:ubuntu /opt/quanty-mcpd
tar -xzf /tmp/quanty-mcpd.tgz -C /opt/quanty-mcpd --strip-components=1
rm -f /tmp/quanty-mcpd.tgz
printf '{"port":11431,"servers":{}}\n' > /opt/quanty-mcpd/state/config.json
sudo install -m 0644 /tmp/quanty-mcpd.service /etc/systemd/system/quanty-mcpd.service
sudo systemctl daemon-reload
sudo systemctl enable --now quanty-mcpd.service
REMOTE
```

The unit file is kept next to this document as `quanty-mcpd.service`.

## Verification

```bash
systemctl is-active quanty-mcpd                 # active
systemctl is-enabled quanty-mcpd                # enabled
ss -ltnp | grep 11431                           # 127.0.0.1:11431 only (never 0.0.0.0)
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:11431/          # 200
curl -sS http://127.0.0.1:11431/api/status                                  # JSON, port 11431
journalctl -u quanty-mcpd -n 30 --no-pager
```

## Backup before changes

```bash
sudo tar -czf /home/ubuntu/quanty-mcpd-backup-$(date +%Y%m%d-%H%M%S).tgz \
  /opt/quanty-mcpd /etc/systemd/system/quanty-mcpd.service
```

## Rollback (complete removal)

```bash
sudo systemctl disable --now quanty-mcpd.service
sudo rm -f /etc/systemd/system/quanty-mcpd.service
sudo systemctl daemon-reload
sudo rm -rf /opt/quanty-mcpd
```

Restoring a backup: extract the tarball to `/`, then `sudo systemctl daemon-reload && sudo systemctl enable --now quanty-mcpd.service`.

## Adding a shared MCP server

```bash
sudo -u ubuntu env MCPD_HOME=/opt/quanty-mcpd/state \
  /usr/bin/node /opt/quanty-mcpd/src/cli.js add <name> -- <command> [args...]
sudo systemctl restart quanty-mcpd
```

Do not add servers that bind their own public ports; mcpd supervises stdio children only.
