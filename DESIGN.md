# hiveos-cli-mcp — Design (Phase 1)

Status: phase-1 design + scaffold. No live Hive account changes are made by
this phase. Endpoints marked **verified** were exercised by the author's existing
private Hive connector (2026-12-13); endpoints marked **spec** come from the
public Hive OS API v2 surface / connector notes and must be re-verified
against a live read in phase 2 before any write path is enabled.

## 1. Purpose and non-goals

One Python package (stdlib-first, zero required third-party deps) that gives
humans and agents the same two surfaces over the Hive OS API v2
(`https://api2.hiveos.farm/api/v2`):

- `hive` — a scriptable CLI (JSON out by default, `--human` for tables).
- `hive-mcp` — a stdio MCP server (newline-delimited JSON-RPC 2.0, protocol
  `2024-11-05`), mirroring the proven stdlib pattern of
  `hiveswitch/tools/hiveswitch-mcp.py` (fork v1.2.0): no SDK, no network
  listener, tool errors returned as `isError` results, never a crash.

Non-goals (phase 1): no web UI, no daemon, no hosted endpoint, no token
storage in the repo, no Hive account mutations in tests.

Prior art (compressed research, phase 0 redo — see repo issue notes):
no maintained HiveOS-mining MCP server or full-coverage CLI was found.
Search collisions are unrelated projects (Hive blockchain, Hive smart-home,
Apache Hive metastore, an unrelated tracing product also named "hiveos").
Borrowed ideas: read-only-by-default + explicit opt-in for writes (Hive
blockchain reference MCP), generated/typed schemas where practical, and
hiveswitch-mcp's stdlib stdio transport, curated errors, and test harness.

## 2. API coverage matrix

Legend: R = read (open), W = write (dry-run + confirm rules, §5).
CLI prefix is `hive`; MCP tools are `hive_*`.

| # | Resource family | API routes (v2) | CLI commands | MCP tools | R/W |
|---|---|---|---|---|---|
| 1 | Account | `GET /account` **verified** | `hive account show` | `hive_account` | R |
| 2 | Farms | `GET /farms`, `GET /farms/{id}` spec | `hive farms list`, `hive farms get FARM` | `hive_farms`, `hive_farm` | R |
| 3 | Farm stats | `GET /farms/{id}/stats` **verified (shape)** | `hive farms stats FARM` | `hive_farm_stats` | R |
| 4 | Workers | `GET /farms/{f}/workers`, `GET /farms/{f}/workers/{w}` **verified** | `hive workers list FARM`, `hive workers get FARM WORKER` | `hive_workers`, `hive_worker` | R |
| 5 | Worker messages | `GET /farms/{f}/workers/messages` **verified** (exec results land here) | `hive workers messages FARM [--worker W]` | `hive_worker_messages` | R |
| 6 | Worker commands | `POST /farms/{f}/workers/{w}/command` **verified** for `exec`; enum: reboot, shutdown, upgrade, miner, teleconsole, hssh, exec, rom upload/download, asic_upgrade, octofan_recalibrate, benchmark_stop, donnager_relay_switch, pool_test | `hive workers command FARM WORKER CMD [--data JSON]`; convenience: `hive workers exec/reboot/shutdown/miner-restart FARM WORKER` | `hive_worker_command`, `hive_worker_exec` | W |
| 7 | Flight sheets | `GET /farms/{f}/fs`, `GET /farms/{f}/fs/{id}` **verified**; account-level `PATCH /fs/{id}` **verified** (empty body on success; farm-scoped PATCH is 404, PUT/POST 405 — read back to confirm) | `hive fs list FARM`, `hive fs get FARM FS`, `hive fs update FS --file items.json`, `hive fs apply FARM WORKER FS` (via worker command/spec, phase 2 verify) | `hive_flight_sheets`, `hive_flight_sheet`, `hive_fs_update`, `hive_fs_apply` | R/W |
| 8 | Wallets | `GET /farms/{f}/wallets`, `GET/POST/PATCH/DELETE /farms/{f}/wallets/{id}` spec | `hive wallets list/get/create/update/delete` | `hive_wallets`, `hive_wallet`, `hive_wallet_create`, `hive_wallet_update`, `hive_wallet_delete` | R/W |
| 9 | Overclock profiles | `GET /farms/{f}/oc`, item CRUD spec | `hive oc list/get/create/update/delete` | `hive_oc_profiles`, `hive_oc_profile`, `hive_oc_create`, `hive_oc_update`, `hive_oc_delete` | R/W |
| 10 | Tags | `GET /farms/{f}/tags`, CRUD spec | `hive tags list/create/delete` | `hive_tags`, `hive_tag_create`, `hive_tag_delete` | R/W |
| 11 | Schedules | `GET /farms/{f}/schedules`, CRUD spec | `hive schedules list/get/create/update/delete` | `hive_schedules`, `hive_schedule_create`, `hive_schedule_update`, `hive_schedule_delete` | R/W |
| 12 | Pools / miner configs | surfaced inside flight-sheet items (`miner_config`, pool, template); no standalone family assumed | `hive fs get` (inspect) | `hive_flight_sheet` | R |
| 13 | ASIC workers | worker objects with ASIC type; commands in family 6 enum | `hive workers …` (same commands) | same as 4/6 | R/W |
| 14 | Notifications / activity | worker messages (family 5) are the verified activity feed; no separate family assumed | `hive workers messages` | `hive_worker_messages` | R |
| 15 | Access / SSH keys (account) | Hive web-UI access settings can rewrite rig `authorized_keys` (connector note); no verified API route — treated as SSH-layer concern (§6), not an API family | `hive ssh keys …` (§6) | `hive_ssh_key_status` (§6) | R/W(ssh) |
| 16 | Billing / money | `data[].money` on farms **verified** (balance, daily/monthly cost, paid state) | `hive farms list` / `hive account show` | `hive_farms`, `hive_account` | R |
| 17 | Summary (agent-shaped) | composed client-side from 2+4+3 (like hermes-hiveos `hiveos_summary`: per-worker hashrate/problems/power/max-temp + fleet totals; hashrates live in `miners_summary.hashrates` raw H/s — API has no unit field; GPU readings in `gpu_stats` merged with `gpu_info` by `bus_id`) | `hive summary` | `hive_summary` | R |

Families 8–11 write routes are **spec**: phase 2 must verify each with a
read + a dry-run-shaped request before enabling writes; until then the CLI
exposes them but the client refuses non-GET without `--confirm` and the
phase-2 verification flag in config (`allow_unverified_writes`, default off).

## 3. CLI command tree (binary: `hive`)

```
hive [--config PATH] [--json|--human] [--dry-run]
  account show
  farms list|get|stats
  workers list|get|messages|command|exec|reboot|shutdown|miner-restart
  fs list|get|update|apply
  wallets list|get|create|update|delete
  oc list|get|create|update|delete
  tags list|create|delete
  schedules list|get|create|update|delete
  summary [--farm FARM]
  ssh status|exec|add-key|remove-key        (phase 3 build, §6)
  mcp                                        (alias: run the stdio server)
  doctor                                     (config + auth + UA self-check, read-only)
```

Conventions: IDs are positional; payloads come from `--file` or stdin JSON
(never inline secrets); exit codes 0 ok, 2 usage, 3 auth, 4 API, 5 transport.

## 4. MCP tool list

Reads (open): `hive_account`, `hive_farms`, `hive_farm`, `hive_farm_stats`,
`hive_workers`, `hive_worker`, `hive_worker_messages`, `hive_flight_sheets`,
`hive_flight_sheet`, `hive_wallets`, `hive_oc_profiles`, `hive_tags`,
`hive_schedules`, `hive_summary`, `hive_ssh_key_status`.
Writes (each takes `dry_run: bool = true` and, for destructive ops,
`confirm: bool = false`): `hive_worker_command`, `hive_worker_exec`,
`hive_fs_update`, `hive_fs_apply`, `hive_wallet_create`,
`hive_wallet_update`, `hive_wallet_delete`, `hive_oc_create`,
`hive_oc_update`, `hive_oc_delete`, `hive_tag_create`, `hive_tag_delete`,
`hive_schedule_create`, `hive_schedule_update`, `hive_schedule_delete`,
`hive_ssh_exec`, `hive_ssh_add_key`.
Scaffold implements the read set + `hive_worker_exec` end-to-end against the
client; remaining write tools are registered with schemas and return a
curated `not_implemented_phase` error until their phase lands — an agent can
discover the full surface from `tools/list` on day one. The ssh tools
(`hive_ssh_key_status`, `hive_ssh_exec`, `hive_ssh_add_key`) are implemented
in phase 3 (§6); `hive_ssh_add_key` is destructive (confirm required).

## 5. Config / auth / safety model

- Token sources, first match wins: `HIVE_API_TOKEN` env var, then config
  file key `api_token`. Config file: `$HIVE_CONFIG` or
  `~/.config/hiveos-cli/config.toml` (minimal TOML subset parser, stdlib);
  loader **refuses a config file with permissions looser than 0o600** when it
  contains a token. Token is never printed, logged, or accepted as a CLI
  argument; `hive doctor` reports only `token: present (source: env|file)`.
- Optional `X-Security-Code` (2FA) header from `HIVE_SECURITY_CODE` env only.
- Cloudflare: every request sends a browser-like User-Agent (the Hive API
  403s the default Python UA even with a valid token — proven 2026-12-13),
  redirects are refused on authenticated requests, timeouts are explicit.
- Curated errors: 401 → `auth_rejected`, 403 + HTML body → `cloudflare_block`
  (check UA before suspecting the token), 404/405/422 mapped with the API's
  message, transport errors → `transport_error`. No raw tracebacks in MCP
  results; no response body echoed if it could contain a token.
- Safety: read tools open. **Every** mutating CLI command and MCP tool
  supports dry-run (CLI `--dry-run`, MCP `dry_run`, default **true** for MCP
  writes) which prints/returns the exact request it *would* send and sends
  nothing. Destructive ops (delete, shutdown, fs update) additionally need
  `--confirm` / `confirm: true`. Every executed mutation appends one JSON
  line (timestamp, tool/command, method, path, status — never the token or
  payload secrets like wallet private data) to the audit log
  (`~/.local/state/hiveos-cli/audit.log`, 0o600 dir).

## 6. SSH layer (built in phase 3)

Goal: reach a rig's shell by the best available transport, in order:
(1) direct SSH when on the rig's LAN or tailnet, (2) SSH via a jump host on
the same subnet, (3) Hive API `exec` command as the universal fallback
(works for any *online* worker; results read back from worker messages).

- **Config-driven inventory** — no live IPs/hostnames in this public repo.
  `~/.config/hiveos-cli/rigs.toml` (0o600) entries:
  `name, farm_id, worker_id, lan_host (placeholder e.g. 192.0.2.10),
  ssh_user = "user", subnet_group, jump_via (another rig name), keys =
  [key names]`. Shipped `examples/rigs.example.toml` uses placeholders only.
- **Key inventory/status**: `hive ssh status` reports, per rig, which of the
  configured public keys (by fingerprint only) are present in the rig's
  `authorized_keys` — read via the best transport — and which rigs are
  pending (offline). Key fingerprints are identifiers, not secrets; private
  keys never leave their owner machine and are never read by this tool.
- **Exec**: `hive ssh exec RIG "cmd"` picks a transport, records which one
  in the audit log, and for the Hive-exec fallback polls worker messages for
  the queued command id (info = ran, error = failed). Direct SSH uses the
  system `ssh` binary with `IdentitiesOnly=yes` and an explicit key file —
  no shell interpolation (argv list).
- **Jump hosts**: a rig on subnet group A reaches group B only through a
  configured jump rig in B (`ProxyJump`); the tool builds the ssh argv from
  config and fails closed (curated `no_route`) instead of guessing.
- **Durability note**: Hive can rewrite `authorized_keys` when web-UI access
  settings sync; `ssh status` drift is therefore a first-class report, and
  re-adding a key is a confirmed write (`hive ssh add-key RIG KEYNAME`).

## 7. Package layout

```
pyproject.toml            # console scripts: hive, hive-mcp
src/hiveos_cli/
  __init__.py  config.py  client.py  errors.py
  cli.py       mcp_server.py  ssh_layer.py (interface + no_route stub)
tests/                    # unittest, FakeTransport — no network, no token
DESIGN.md  README.md  LICENSE (MIT)  examples/rigs.example.toml
```

Tests run with `python3 -m unittest discover -s tests -v` on a stock
Python ≥3.10 with no installs.
