"""Curated errors: callers (CLI/MCP) show these, never raw tracebacks."""


class HiveError(Exception):
    code = "hive_error"
    exit_code = 4

    def __init__(self, message, status=None):
        super().__init__(message)
        self.message = message
        self.status = status

    def __str__(self):
        return "%s: %s" % (self.code, self.message)


class ConfigError(HiveError):
    code = "config_error"
    exit_code = 2


class AuthError(HiveError):
    code = "auth_rejected"
    exit_code = 3


class CloudflareBlock(HiveError):
    code = "cloudflare_block"
    exit_code = 4


class TransportError(HiveError):
    code = "transport_error"
    exit_code = 5


class DryRun(HiveError):
    """Raised internally to short-circuit a mutation in dry-run mode."""
    code = "dry_run"
    exit_code = 0


class NotImplementedPhase(HiveError):
    code = "not_implemented_phase"
