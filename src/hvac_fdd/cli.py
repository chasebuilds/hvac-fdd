"""Command line: demo, check, report, policy, rules."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hvac_fdd import __version__
from hvac_fdd.analysis import Analysis, analyze
from hvac_fdd.demo import write_demo
from hvac_fdd.html_report import to_html
from hvac_fdd.loader import InputError, load
from hvac_fdd.policy import POLICY_TOML, PolicyError, load_policy
from hvac_fdd.reports import findings_csv, to_json, to_text
from hvac_fdd.rules import RULES


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hvac-fdd", description="HVAC fault detection and "
                                "diagnostics on BAS trend logs: a review queue with estimates.")
    p.add_argument("--version", action="version", version=f"hvac-fdd {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("folder", help="a folder with units.csv, schedule.csv, rates.csv and "
                        "trends/<unit>.csv")
        sp.add_argument("--policy", help="policy TOML (default: the built-in example policy)")
        sp.add_argument("-o", "--output", help="write to this file instead of stdout")

    d = sub.add_parser("demo", help="write the synthetic inputs and every output")
    d.add_argument("folder")
    d.add_argument("--inputs-only", action="store_true")
    d.add_argument("--seed", type=int, default=None, help="generator seed (default: the "
                   "committed demo's)")
    c = sub.add_parser("check", help="list findings as CSV, exit 1 if any data error")
    common(c)
    c.add_argument("--rule", help="only this rule, such as HV003 or DQ002")
    c.add_argument("--unit", help="only this unit, such as AHU-2")
    r = sub.add_parser("report", help="the full report")
    common(r)
    r.add_argument("--format", choices=["text", "json", "html", "csv"], default="text")
    po = sub.add_parser("policy", help="print the built-in example policy")
    po.add_argument("-o", "--output")
    sub.add_parser("rules", help="list the review rules and data-quality rules")
    return p


def _emit(text: str, output: str | None) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)


def _analysis(args: argparse.Namespace) -> Analysis:
    return analyze(load(args.folder), load_policy(args.policy))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "demo":
            kw = {} if args.seed is None else {"seed": args.seed}
            files = write_demo(args.folder, args.inputs_only, **kw)
            print(f"wrote {len(files)} files under {args.folder}")
            return 0
        if args.cmd == "policy":
            _emit(POLICY_TOML, args.output)
            return 0
        if args.cmd == "rules":
            for x in RULES.values():
                print(f"{x.id}  {x.severity:<6} {x.title}")
            return 0
        if args.cmd == "check" and args.rule and args.rule.upper() not in RULES:
            print(f"error: unknown rule {args.rule}", file=sys.stderr)
            return 2
        an = _analysis(args)
        if args.cmd == "check":
            if args.unit and args.unit not in an.inputs.units:
                print(f"error: unknown unit {args.unit}", file=sys.stderr)
                return 2
            if args.rule:
                rid = args.rule.upper()
                an.inputs.issues[:] = [i for i in an.inputs.issues if i.rule == rid]
                an.findings[:] = [f for f in an.findings if f.rule == rid]
            if args.unit:
                an.inputs.issues[:] = [i for i in an.inputs.issues if i.unit == args.unit]
                an.findings[:] = [f for f in an.findings if f.unit == args.unit]
            _emit(findings_csv(an), args.output)
            return 1 if an.inputs.issues else 0
        fmt = args.format
        out = {"html": to_html, "json": to_json, "csv": findings_csv}.get(fmt, to_text)(an)
        _emit(out, args.output)
        return 0
    except (InputError, PolicyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
