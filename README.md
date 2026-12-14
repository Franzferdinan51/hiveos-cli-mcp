# hiveos-cli-mcp

A standalone CLI (`hive`) and MCP server (`hive-mcp`) for managing
[Hive OS](https://hiveos.farm) mining farms from the terminal or from an
AI agent — full Hive OS API v2 coverage plus an SSH layer for reaching
rigs directly. Stdlib-first Python: no required third-party dependencies.

> Status: phase 4 — audit fixes (0.3.1) on top of the phase-3 SSH layer
> (rig inventory, key status, exec transports, add/remove-key) and the
> phase-2 full API family coverage (CLI + MCP, shared client + shaping
> layer; spec writes guarded, see DESIGN.md §2). See [DESIGN.md](DESIGN.md) for the full
> API coverage matrix, command tree, tool list, and safety model.

## Quick start

```sh
export HIVE_API_TOKEN=...        # or a 0600 config file, see DESIGN.md §5
python3 -m pip install -e .
hive doctor                      # read-only config/auth self-check
hive farms list
hive summary
```

MCP (stdio, e.g. for an MCP client config):

```json
{ "mcpServers": { "hiveos": {
  "command": "hive-mcp",
  "env": { "HIVE_API_TOKEN": "..." } } } }
```

## Safety

Read tools are open. Every mutating command/tool supports dry-run
(MCP writes default to `dry_run: true`); destructive operations also
require an explicit confirm flag. Mutations are audit-logged without
secrets. Tokens are never printed or logged.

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
usage: hive workers [-h] [--data DATA]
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
