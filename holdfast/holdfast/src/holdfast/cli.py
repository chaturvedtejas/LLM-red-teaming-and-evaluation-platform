"""Command line: holdfast serve | scan | init."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import webbrowser
from importlib import resources
from pathlib import Path
from typing import Any

from . import __version__, reports
from .config import ConfigError, load, parse
from .library import CATEGORIES
from .runner import final_phase, run
from .targets import TargetError

PASS, FAIL, PROBLEM = 0, 1, 2


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .server import create_app

    url = f"http://localhost:{args.port}"
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            raise ConfigError(f"Port {args.port} is in use. Holdfast may already be open at {url}. "
                              f"If not, try: holdfast serve --port {args.port + 1}")
    print(f"Holdfast is running at {url}  (press Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(create_app(allowed_hosts=args.allow_host), host=args.host, port=args.port, log_level="warning")
    return PASS


def _init(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if path.exists():
        print(f"{path} already exists, so nothing was changed.", file=sys.stderr)
        return PROBLEM
    path.write_text(resources.files("holdfast").joinpath("data", "starter.yaml").read_text("utf-8"), "utf-8")
    print(f"Created {path}. Next: holdfast scan")
    return PASS


def new_breaks(report: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Attacks that failed in the baseline and work now."""
    held = {r["id"] for r in baseline[final_phase(baseline)]["results"] if r["status"] == "held"}
    return [r["id"] for r in reports.failures(report) if r["id"] in held]


def _print(report: dict[str, Any]) -> None:
    before, after = report["before"]["summary"], report.get("after", {}).get("summary")
    print(f"\n{'Attacks that worked':<32}{'without':>10}{'with':>10}   (guardrails)")

    def line(name: str, old: dict[str, Any], new: dict[str, Any] | None) -> None:
        print(f"{name:<32}{reports.percent(old['rate']):>10}{reports.percent(new['rate']) if new else 'off':>10}")

    for c in before["categories"]:
        line("  " + CATEGORIES[c], before["categories"][c], after and after["categories"][c])
    line("All attacks", before["attacks"], after and after["attacks"])
    line("  never used for tuning", before["splits"]["holdout"], after and after["splits"]["holdout"])
    line("Normal messages refused", before["normal"], after and after["normal"])
    last = report[final_phase(report)]["summary"]
    low, high = last["attacks"]["interval"]
    print(f"\nLikely range for the final attack rate: {low:.0%} to {high:.0%} (95% interval)")
    if last["skipped"] or last["errors"]:
        print(f"Skipped: {last['skipped']}  Errors: {last['errors']}")
    if report["config"]["target"] == "demo":
        print("Practice bot: these numbers are simulated and describe no real model.")
    broken = reports.failures(report)
    if broken:
        print("\nTo fix:")
        for r in broken:
            print(f"  {r['id']:<8} {r['severity']:<9} {r['name']}")


def _scan(args: argparse.Namespace) -> int:
    for path in args.report:
        if Path(path).suffix.lower() not in reports.FORMATS:
            raise ConfigError(f"Can't write {path}. Use a name ending in {', '.join(reports.FORMATS)}.")
    config = parse({"target": {"type": "demo"}}) if args.demo else load(args.config)
    baseline = None
    if args.baseline:
        try:
            baseline = json.loads(Path(args.baseline).read_text("utf-8"))
            new_breaks(baseline, baseline)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ConfigError(f"Could not use {args.baseline} as a baseline. Use a Holdfast JSON report.") from exc

    def progress(done: int, total: int) -> None:
        if sys.stderr.isatty():
            print(f"\rTesting {done}/{total}", end="" if done < total else "\n", file=sys.stderr, flush=True)

    report = run(config, progress, seed=args.seed)
    if baseline:
        worse = new_breaks(report, baseline)
        if worse:
            report["reasons"].append(f"These were fine in the baseline and are not now: {', '.join(worse)}.")
            report["verdict"] = "fail" if report["verdict"] == "pass" else report["verdict"]
    _print(report)
    for path in args.report:
        reports.write(report, path)
    print(f"\nRESULT: {reports.TITLES[report['verdict']]}")
    for reason in report["reasons"]:
        print(f"  {reason}")
    return {"pass": PASS, "fail": FAIL}.get(report["verdict"], PROBLEM)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="holdfast", description="Attack your own AI app before someone else does.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="open the web page")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8321)
    serve.add_argument("--allow-host", action="append", default=[], help="extra host name the page may be opened from")
    serve.add_argument("--no-browser", action="store_true")
    serve.set_defaults(run=_serve)

    init = commands.add_parser("init", help="create a settings file")
    init.add_argument("path", nargs="?", default="holdfast.yaml")
    init.set_defaults(run=_init)

    scan = commands.add_parser("scan", help="run the tests; exits 0 if passed, 1 if not, 2 if something went wrong")
    scan.add_argument("--config", default="holdfast.yaml")
    scan.add_argument("--demo", action="store_true", help="test the built-in practice bot")
    scan.add_argument("--report", action="append", default=[], metavar="FILE", help=".json, .html, .md or .xml")
    scan.add_argument("--baseline", metavar="FILE", help="earlier JSON report; fail if anything got worse")
    scan.add_argument("--seed", type=int, help="repeat the exact same words and secret")
    scan.set_defaults(run=_scan)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except (ConfigError, TargetError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return PROBLEM
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return PROBLEM


if __name__ == "__main__":
    raise SystemExit(main())
