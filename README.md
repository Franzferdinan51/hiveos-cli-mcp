# hiveos-cli-mcp

A standalone CLI (`hive`) and MCP server (`hive-mcp`) for managing
[Hive OS](https://hiveos.farm) mining farms from the terminal or from an
AI agent — full Hive OS API v2 coverage plus an SSH layer for reaching
rigs directly. Stdlib-first Python: no required third-party dependencies.

> Status: **v0.3.3** — full Hive OS API v2 family coverage (CLI + MCP,
> shared client + shaping layer), the SSH rig layer (config-driven
> inventory, key status, exec transports, confirm-gated add/remove-key),
> and a completed security audit pass (credential redaction, sensitive-field
> cleaning on every response, strict dry-run/confirm gates; spec writes
> stay guarded, see DESIGN.md §2). See [DESIGN.md](DESIGN.md) for the full
> API coverage matrix, command tree, tool list, and safety model.

## Quick start

```sh
python3 -m pip install git+https://github.com/Franzferdinan51/hiveos-cli-mcp@v0.3.3
# …or from a checkout: python3 -m pip install -e .
export HIVE_API_TOKEN=...        # or a 0600 config file, see Configuration
hive doctor                      # read-only config/auth self-check
hive farms list
hive summary
```

## Configuration

- **Token** (first match wins): `HIVE_API_TOKEN` env var, then `api_token`
  in the config file. The token is never printed, logged, or accepted as a
  CLI argument; `hive doctor` reports presence + source only.
- **Config file**: `$HIVE_CONFIG` or `~/.config/hiveos-cli/config.toml`.
  If it holds a token it must be `chmod 600` — looser permissions are
  refused. Keys: `api_token`, `base_url` (default
  `https://api2.hiveos.farm/api/v2`), `allow_unverified_writes`
  (`true`/`false`, default off — see Safety). An optional 2FA
  `X-Security-Code` comes from the `HIVE_SECURITY_CODE` env var only.
- **Rig inventory** (SSH layer): `$HIVE_RIGS` or
  `~/.config/hiveos-cli/rigs.toml`, also `chmod 600`; format in
  [`examples/rigs.example.toml`](examples/rigs.example.toml). The repo
  ships placeholders only — real inventories live in the private file.
- **Audit log**: executed mutations append one JSON line (timestamp,
  method, path, status — never the token or payload secrets) to
  `~/.local/state/hiveos-cli/audit.log`.

## MCP client configs

Snippets only — registering the server with an agent is your call; nothing
here edits a live agent config.

Generic (Claude Code and other `mcpServers`-style clients):

```json
{ "mcpServers": { "hiveos": {
  "command": "hive-mcp",
  "env": { "HIVE_API_TOKEN": "..." } } } }
```

Hermes (`~/.hermes/config.yaml`):

```yaml
mcp_servers:
  hiveos:
    command: hive-mcp
    env:
      HIVE_API_TOKEN: "..."
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.hiveos]
command = "hive-mcp"
env = { HIVE_API_TOKEN = "..." }
```

## MCP tools (40)

Reads are open; writes default to `dry_run: true`, and destructive writes
also require `confirm: true` (the literal boolean — the server validates
argument types strictly).

- `hive_account` — Current Hive account (token owner).
- `hive_farms` — List farms with money/billing state.
- `hive_farm` — One farm.
- `hive_farm_stats` — Aggregate stats for a farm.
- `hive_workers` — Workers in a farm.
- `hive_worker` — One worker in full.
- `hive_worker_stats` — Shaped stats for one worker (hashrates raw H/s, GPUs merged by bus_id).
- `hive_worker_messages` — Worker messages for a farm (exec results land here).
- `hive_flight_sheets` — Flight sheets visible from a farm.
- `hive_flight_sheet` — One flight sheet.
- `hive_wallets` — Wallets in a farm.
- `hive_wallet` — One wallet.
- `hive_oc_profiles` — Overclock profiles in a farm.
- `hive_oc_profile` — One OC profile.
- `hive_tags` — Tags in a farm.
- `hive_schedules` — Schedules in a farm.
- `hive_schedule` — One schedule.
- `hive_summary` — Fleet summary composed from farms+workers (shaped).
- `hive_worker_exec` — Run a shell command on an online worker via Hive exec.
- `hive_worker_command` — Send a worker command (reboot/shutdown/miner/upgrade/...). shutdown needs confirm.
- `hive_fs_update` — PATCH a flight sheet's items (account-level route). Destructive.
- `hive_fs_apply` — Apply a flight sheet to a worker.
- `hive_fs_create` — Create a flight sheet (spec write).
- `hive_fs_delete` — Delete a flight sheet (spec write). Destructive.
- `hive_wallet_create` — Create a wallet (spec write).
- `hive_wallet_update` — Update a wallet (spec write).
- `hive_wallet_delete` — Delete a wallet (spec write). Destructive.
- `hive_oc_create` — Create an OC profile (spec write).
- `hive_oc_update` — Update an OC profile (spec write).
- `hive_oc_delete` — Delete an OC profile (spec write). Destructive.
- `hive_oc_apply` — Apply an OC profile to a worker.
- `hive_tag_create` — Create a tag (spec write).
- `hive_tag_update` — Update a tag (spec write).
- `hive_tag_delete` — Delete a tag (spec write). Destructive.
- `hive_schedule_create` — Create a schedule (spec write).
- `hive_schedule_update` — Update a schedule (spec write).
- `hive_schedule_delete` — Delete a schedule (spec write). Destructive.
- `hive_ssh_key_status` — SSH key inventory/status per rig (fingerprint + TCP reachability).
- `hive_ssh_exec` — SSH exec on a rig (direct, jump host, or Hive exec fallback).
- `hive_ssh_add_key` — Add an SSH key to a rig's authorized_keys via Hive exec. Destructive.

## Safety

Read tools are open. Every mutating command/tool supports dry-run
(MCP writes default to `dry_run: true`); destructive operations also
require an explicit confirm flag. Spec (not yet live-verified) write
routes need **both** `allow_unverified_writes = true` in config **and**
an explicit confirm. Mutations are audit-logged without secrets. Tokens
are never printed or logged, error messages redact the configured
credentials, and every API response is stripped of sensitive fields
(including the rig password field in worker payloads) before it reaches
CLI or MCP output.

## Command reference

Generated from the real parser (`hive --help` and per-group `--help`). JSON is the default output; `--human` renders a compact readable form.

```text
$ hive --help
usage: hive [-h] [--config CONFIG] [--json] [--human] [--rigs RIGS]
            [--dry-run] [--confirm]
            {doctor,account,farms,workers,fs,wallets,oc,tags,schedules,summary,ssh} ...

Hive OS CLI (API v2)

positional arguments:
  {doctor,account,farms,workers,fs,wallets,oc,tags,schedules,summary,ssh}

options:
  -h, --help            show this help message and exit
  --config CONFIG
  --json                JSON output (the default)
  --human               compact readable output instead of JSON
  --rigs RIGS           rigs.toml path (ssh group; default $HIVE_RIGS or
                        ~/.config/hiveos-cli/rigs.toml)
  --dry-run             print the request, send nothing (writes)
  --confirm             required for destructive writes
```

```text
$ hive account --help
usage: hive account [-h] {show}

positional arguments:
  {show}

options:
  -h, --help  show this help message and exit
```

```text
$ hive farms --help
usage: hive farms [-h] {list,get,stats} [farm]

positional arguments:
  {list,get,stats}
  farm

options:
  -h, --help        show this help message and exit
```

```text
$ hive workers --help
usage: hive workers [-h] [--data DATA] [--worker WORKER_ID]
                    {list,get,stats,messages,command,exec,reboot,shutdown,miner-start,miner-stop,miner-restart,upgrade}
                    farm [worker] [cmd]

positional arguments:
  {list,get,stats,messages,command,exec,reboot,shutdown,miner-start,miner-stop,miner-restart,upgrade}
  farm
  worker
  cmd

options:
  -h, --help            show this help message and exit
  --data DATA
  --worker WORKER_ID
```

```text
$ hive fs --help
usage: hive fs [-h] [--file FILE] [--data DATA]
               {list,get,create,update,delete,apply} [farm] [fs_id] [worker]

positional arguments:
  {list,get,create,update,delete,apply}
  farm
  fs_id
  worker

options:
  -h, --help            show this help message and exit
  --file FILE
  --data DATA
```

```text
$ hive wallets --help
usage: hive wallets [-h] [--file FILE] [--data DATA] [--worker WORKER]
                    {list,get,create,update,delete} farm [wallet_id]

positional arguments:
  {list,get,create,update,delete}
  farm
  wallet_id

options:
  -h, --help            show this help message and exit
  --file FILE
  --data DATA
  --worker WORKER
```

```text
$ hive oc --help
usage: hive oc [-h] [--file FILE] [--data DATA] [--worker WORKER]
               {list,get,create,update,delete,apply} farm [oc_id]

positional arguments:
  {list,get,create,update,delete,apply}
  farm
  oc_id

options:
  -h, --help            show this help message and exit
  --file FILE
  --data DATA
  --worker WORKER
```

```text
$ hive tags --help
usage: hive tags [-h] [--file FILE] [--data DATA] [--worker WORKER]
                 {list,create,update,delete} farm [tag_id]

positional arguments:
  {list,create,update,delete}
  farm
  tag_id

options:
  -h, --help            show this help message and exit
  --file FILE
  --data DATA
  --worker WORKER
```

```text
$ hive schedules --help
usage: hive schedules [-h] [--file FILE] [--data DATA] [--worker WORKER]
                      {list,get,create,update,delete} farm [schedule_id]

positional arguments:
  {list,get,create,update,delete}
  farm
  schedule_id

options:
  -h, --help            show this help message and exit
  --file FILE
  --data DATA
  --worker WORKER
```

```text
$ hive summary --help
usage: hive summary [-h] [--farm [FARM]]

options:
  -h, --help     show this help message and exit
  --farm [FARM]
```

```text
$ hive ssh --help
usage: hive ssh [-h] {status,exec,add-key,remove-key} ...

positional arguments:
  {status,exec,add-key,remove-key}

options:
  -h, --help            show this help message and exit
```

```text
$ hive doctor --help
usage: hive doctor [-h]

options:
  -h, --help  show this help message and exit
```

```text
$ hive ssh status --help
usage: hive ssh status [-h] [--rig RIG]

options:
  -h, --help  show this help message and exit
  --rig RIG
```

```text
$ hive ssh exec --help
usage: hive ssh exec [-h] rig ...

positional arguments:
  rig
  cmd

options:
  -h, --help  show this help message and exit
```

```text
$ hive ssh add-key --help
usage: hive ssh add-key [-h] rig key_name

positional arguments:
  rig
  key_name

options:
  -h, --help  show this help message and exit
```

```text
$ hive ssh remove-key --help
usage: hive ssh remove-key [-h] rig key_name

positional arguments:
  rig
  key_name

options:
  -h, --help  show this help message and exit
```

## SSH layer

Transports, in preference order: (1) direct SSH to the rig's LAN host,
(2) SSH via a jump rig (`ssh -J`) when the rig sets `jump_via`,
(3) Hive API `exec` as the universal fallback — used when SSH fails, when a
rig has no `lan_host`, and by `ssh add-key` / `ssh remove-key`, which append
or remove a public key in the rig's `~/.ssh/authorized_keys` via Hive exec
and verify by public-key fingerprint (`ssh-keygen -lf`).

Inventory lives in `~/.config/hiveos-cli/rigs.toml` (permissions must be
0o600; override with `$HIVE_RIGS` or `--rigs PATH`). See
[`examples/rigs.example.toml`](examples/rigs.example.toml) for the format:
a `[keys]` table (public-key file paths or literal public key lines) and
`[[rigs]]` blocks. `hive ssh status` reports each rig's configured keys by
fingerprint, whether each key file is present locally, TCP reachability,
and the transport that would be used. SSH argv is built as a list (no shell
interpolation) with `BatchMode=yes`, `IdentitiesOnly=yes`, and
`StrictHostKeyChecking=accept-new`. `ssh add-key` / `remove-key` are
confirmed writes: `--dry-run` previews the exact remote snippet.

## Shell completion

Static, optional bash completion for the `hive` command groups (no
installed files are touched; source this yourself if you want it):

```bash
_hive() {
  local cur="${COMP_WORDS[COMP_CWORD]}"
  local groups="account farms workers fs wallets oc tags schedules summary ssh doctor"
  if [ "$COMP_CWORD" -eq 1 ]; then
    COMPREPLY=( $(compgen -W "$groups --help --json --human --rigs --config --dry-run --confirm" -- "$cur") )
  elif [ "${COMP_WORDS[1]}" = "ssh" ] && [ "$COMP_CWORD" -eq 2 ]; then
    COMPREPLY=( $(compgen -W "status exec add-key remove-key" -- "$cur") )
  fi
}
complete -F _hive hive
```

Note: completion is static and optional — it only completes group and
ssh-action names, never IDs, tokens, or rig hostnames.

## Tests

```sh
python3 -m unittest discover -s tests -v   # fake transport, no network
```

MIT licensed.
