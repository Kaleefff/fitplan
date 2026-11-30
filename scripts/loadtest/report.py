"""Summaries of T-04 Locust runs (standard library only).

    python scripts/loadtest/report.py summary <run dir>
    python scripts/loadtest/report.py compare <baseline dir> <load dir> [--limit 1.2]

summary: overall p50/p95/p99, error %, requests/s from locust_stats.csv (the steady phase,
thanks to --reset-stats), and the steady-phase peaks of docker_stats.csv (CPU %, memory) and
connections.csv. Writes summary.json next to the CSVs.

compare: p95 per endpoint and overall, the ratio load / baseline, and the endpoints above
the limit (NFR-SCALE: 1.2). Locust stores percentiles rounded to 2 significant digits.
"""

import argparse
import csv
import json
import re
import sys
from pathlib import Path

CONTAINERS = ("fitplan-backend", "fitplan-postgres", "fitplan-locust", "fitplan-mongo")
SETUP_PREFIX = "[setup]"


def _num(value: str) -> float | None:
    return None if value in ("", "N/A") else float(value)


def locust_rows(run: Path) -> dict[str, dict]:
    """Rows of locust_stats.csv by name ("METHOD name"; "Aggregated" for the total)."""
    rows = {}
    with (run / "locust_stats.csv").open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["Name"].startswith(SETUP_PREFIX):
                continue
            key = "Aggregated" if r["Name"] == "Aggregated" else f"{r['Type']} {r['Name']}"
            rows[key] = {
                "requests": int(r["Request Count"]),
                "failures": int(r["Failure Count"]),
                "rps": float(r["Requests/s"]),
                "p50": _num(r["50%"]),
                "p95": _num(r["95%"]),
                "p99": _num(r["99%"]),
                "max": _num(r["Max Response Time"]),
            }
    return rows


def exceptions(run: Path) -> int:
    """Task exceptions (a failed login, a broken answer): not requests, but not a pass either."""
    with (run / "locust_exceptions.csv").open(newline="", encoding="utf-8") as f:
        return sum(int(r["Count"]) for r in csv.DictReader(f))


def _mib(mem: str) -> float:
    match = re.fullmatch(r"([\d.]+)\s*([KMG]i?B|B)", mem.strip())
    if not match:
        return 0.0
    value, unit = float(match[1]), match[2]
    return value * {"B": 1 / 2**20, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}.get(unit, 1)


def peaks(run: Path, steady_from: int) -> dict:
    cpu: dict[str, float] = {}
    mem: dict[str, float] = {}
    with (run / "docker_stats.csv").open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if int(r["epoch"]) < steady_from or r["container"] not in CONTAINERS:
                continue
            name = r["container"].removeprefix("fitplan-")
            cpu[name] = max(cpu.get(name, 0.0), float(r["cpu"].rstrip("%") or 0))
            mem[name] = max(mem.get(name, 0.0), _mib(r["mem"]))
    connections = 0
    with (run / "connections.csv").open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if int(r["epoch"]) >= steady_from:
                connections = max(connections, int(r["total"]))
    return {"cpu_pct": cpu, "mem_mib": mem, "connections": connections}


def summary(run: Path) -> dict:
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    rows = locust_rows(run)
    total = rows["Aggregated"]
    result = {
        "label": meta["label"],
        "config": {
            k: meta[k]
            for k in (
                "users",
                "web_concurrency",
                "db_pool_size",
                "db_max_overflow",
                "db_pool_timeout",
                "steady_s",
                "target",
            )
        },
        "requests": total["requests"],
        "error_pct": round(100 * total["failures"] / total["requests"], 3)
        if total["requests"]
        else None,
        "rps": round(total["rps"], 1),
        "p50": total["p50"],
        "p95": total["p95"],
        "p99": total["p99"],
        "exceptions": exceptions(run),
        "peaks": peaks(run, meta["steady_from"]),
        "endpoints": {k: v for k, v in rows.items() if k != "Aggregated"},
    }
    (run / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def print_summary(s: dict) -> None:
    c, p = s["config"], s["peaks"]
    print(
        f"{s['label']}: {c['users']} users, {c['web_concurrency']} worker(s), pool "
        f"{c['db_pool_size']}+{c['db_max_overflow']}, {c['steady_s']} s steady -> {c['target']}"
    )
    print(
        f"  requests {s['requests']}  rps {s['rps']}  errors {s['error_pct']} %  "
        f"exceptions {s['exceptions']}  p50/p95/p99 {s['p50']}/{s['p95']}/{s['p99']} ms"
    )
    cpu = "  ".join(f"{k} {v:.0f}%" for k, v in sorted(p["cpu_pct"].items()))
    mem = "  ".join(f"{k} {v:.0f} MiB" for k, v in sorted(p["mem_mib"].items()))
    print(f"  peak cpu: {cpu}\n  peak mem: {mem}\n  peak connections: {p['connections']}")
    print(f"  {'endpoint':<44}{'req':>7}{'fail':>6}{'p50':>7}{'p95':>7}{'p99':>7}")
    for name, r in sorted(s["endpoints"].items()):
        print(
            f"  {name:<44}{r['requests']:>7}{r['failures']:>6}"
            f"{r['p50'] or 0:>7.0f}{r['p95'] or 0:>7.0f}{r['p99'] or 0:>7.0f}"
        )


def compare(base: Path, load: Path, limit: float) -> int:
    b, lo = locust_rows(base), locust_rows(load)
    print(f"{'endpoint':<44}{'base p95':>10}{'load p95':>10}{'ratio':>8}")
    above = []
    for name in ["Aggregated", *sorted(k for k in lo if k != "Aggregated")]:
        bp, lp = (b.get(name) or {}).get("p95"), lo[name]["p95"]
        ratio = lp / bp if bp and lp is not None else None
        flag = " > limit" if ratio is not None and ratio > limit else ""
        if flag and name != "Aggregated":
            above.append(name)
        print(
            f"{name:<44}{bp if bp is not None else '-':>10}{lp if lp is not None else '-':>10}"
            f"{f'{ratio:.2f}' if ratio is not None else '-':>8}{flag}"
        )
    print(f"endpoints above {limit}: {', '.join(above) or 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("summary")
    s.add_argument("run", type=Path)
    c = sub.add_parser("compare")
    c.add_argument("baseline", type=Path)
    c.add_argument("load", type=Path)
    c.add_argument("--limit", type=float, default=1.2)
    args = parser.parse_args(argv)
    if args.command == "summary":
        print_summary(summary(args.run))
        return 0
    return compare(args.baseline, args.load, args.limit)


if __name__ == "__main__":
    sys.exit(main())
