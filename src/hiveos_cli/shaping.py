"""Shaping layer: raw Hive API objects -> agent-friendly shapes.

Shared by CLI, MCP and summary so every surface sees the same fields.
Key lessons baked in (connector doc, 2026-12-13):
- hashrates live in miners_summary.hashrates, raw H/s; the API has NO unit
  field, so values are passed through unscaled and labelled raw_hs.
- per-GPU readings live in gpu_stats and must be merged with gpu_info by
  bus_id (gpu_stats entries may lack identity fields).
- worker payloads can carry sensitive fields (e.g. a rig password field in
  raw worker detail) — shaped output drops anything not on the allowlist.
"""
SENSITIVE_KEYS = {"password", "passwd", "token", "api_token", "secret", "private_key"}


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if k.lower() not in SENSITIVE_KEYS}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    return obj


def shape_worker(w):
    if not isinstance(w, dict):
        w = {}
    stats = w.get("stats")
    if not isinstance(stats, dict):
        stats = {}
    miners = w.get("miners_summary")
    if not isinstance(miners, dict):
        miners = {}
    hashrates = miners.get("hashrates") or []
    if not isinstance(hashrates, list):
        hashrates = []
    gpu_info = {g.get("bus_id"): g for g in (w.get("gpu_info") or []) if isinstance(g, dict)}
    gpus = []
    for gs in (w.get("gpu_stats") or []):
        if not isinstance(gs, dict):
            continue
        info = gpu_info.get(gs.get("bus_id"), {})
        gpus.append({"bus_id": gs.get("bus_id"),
                     "model": info.get("model") or gs.get("model"),
                     "temp": gs.get("temp"), "fan": gs.get("fan"),
                     "power": gs.get("power") or gs.get("power_usage")})
    temps = [g["temp"] for g in gpus if isinstance(g.get("temp"), (int, float))]
    powers = [g["power"] for g in gpus if isinstance(g.get("power"), (int, float))]
    return {"id": w.get("id"), "name": w.get("name"),
            "online": bool(stats.get("online")),
            "flight_sheet_id": w.get("flight_sheet", {}).get("id") if isinstance(w.get("flight_sheet"), dict) else w.get("fs_id"),
            "hashrates_raw_hs": hashrates,
            "total_hashrate_raw_hs": sum(h.get("hash", 0) for h in hashrates if isinstance(h, dict) and isinstance(h.get("hash"), (int, float))) or None,
            "miner": miners.get("miner"), "miner_version": (miners.get("versions") or {}).get("miner") if isinstance(miners.get("versions"), dict) else None,
            "gpus": gpus, "gpu_count": len(gpus) or len(gpu_info),
            "max_temp": max(temps) if temps else None,
            "total_power_w": sum(powers) if powers else None,
            "problems": stats.get("problems") or w.get("problems") or []}


def shape_farm(f):
    if not isinstance(f, dict):
        f = {}
    money = f.get("money")
    if not isinstance(money, dict):
        money = {}
    return {"id": f.get("id"), "name": f.get("name"), "workers_count": f.get("workers_count"),
            "balance": money.get("balance"), "daily_cost": money.get("daily_price") or money.get("daily_cost"),
            "monthly_cost": money.get("monthly_price") or money.get("monthly_cost"),
            "paid": money.get("paid"), "timezone": f.get("timezone")}


def shape_fs_item(item):
    """Flight-sheet item with the version-pin fields surfaced explicitly.

    Two pin mechanisms (connector doc): custom miner -> version lives only in
    miner_config.install_url; built-in miner -> miner_config.ver plus the
    item's miner_alt == 'ver. X.Y.Z' (server validates ver against Hive's own
    packaged builds; unknown top-level fields are silently dropped)."""
    mc = item.get("miner_config")
    if not isinstance(mc, dict):
        mc = {}
    return {"coin": item.get("coin"), "miner": item.get("miner"), "miner_alt": item.get("miner_alt"),
            "pool": item.get("pool"), "wallet_id": item.get("wal_id") or item.get("wallet_id"),
            "miner_ver": mc.get("ver"), "install_url": mc.get("install_url"),
            "template": item.get("template")}


def shape_flight_sheet(fs):
    return {"id": fs.get("id"), "name": fs.get("name"), "workers_count": fs.get("workers_count"),
            "items": [shape_fs_item(i) for i in (fs.get("items") or []) if isinstance(i, dict)]}


def shaped(data, kind):
    """Shape a {'data': ...} envelope when kind is known; else clean only."""
    payload = data.get("data") if isinstance(data, dict) else data
    fn = {"worker": shape_worker, "farm": shape_farm, "flight_sheet": shape_flight_sheet}.get(kind)
    if fn is None:
        return _clean(data)
    if isinstance(payload, list):
        return {"data": [fn(x) for x in payload]}
    if isinstance(payload, dict):
        return {"data": fn(payload)}
    return _clean(data)
