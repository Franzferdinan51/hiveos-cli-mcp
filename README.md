# hiveos-cli-mcp

A standalone CLI (`hive`) and MCP server (`hive-mcp`) for managing
[Hive OS](https://hiveos.farm) mining farms from the terminal or from an
AI agent — full Hive OS API v2 coverage plus an SSH layer for reaching
rigs directly. Stdlib-first Python: no required third-party dependencies.

> Status: phase 2 — full API family coverage (CLI + MCP, shared client +
> shaping layer; spec writes guarded, see DESIGN.md §2). See [DESIGN.md](DESIGN.md) for the
> full API coverage matrix, command tree, tool list, and safety model.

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

## Tests

```sh
python3 -m unittest discover -s tests -v   # fake transport, no network
```

MIT licensed.
