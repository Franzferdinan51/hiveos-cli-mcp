"""SSH layer — DESIGN ONLY in phase 1 (build is phase 3). See DESIGN.md §6.

Interface contract:
- inventory comes from a 0o600 rigs.toml (config-driven; no live IPs in repo)
- transport preference: direct SSH > jump-host SSH > Hive API exec fallback
- key status is reported by public-key fingerprint only
"""
from .errors import NotImplementedPhase


def key_status(config, rigs):
    raise NotImplementedPhase("ssh key status is designed (DESIGN.md §6) and built in phase 3")


def ssh_exec(config, rigs, rig_name, command, dry_run=False):
    raise NotImplementedPhase("ssh exec is designed (DESIGN.md §6) and built in phase 3")
