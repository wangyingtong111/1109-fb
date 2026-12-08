"""Command line interface: ``annotate``, ``serve``, ``demo``, ``verify``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .analyzer import analyze_file, analyze_source, write_report
from .demo import run_demo
from .model import CoverageLimitError, Limits
from .service import serve as serve_service
from .text_report import format_text_report
from .verify import run_independent_verification, write_verification_report


def _build_limits(args: argparse.Namespace) -> Limits:
    return Limits(
        max_source_bytes=args.max_source_bytes,
        max_commands=args.max_commands,
        timeout_seconds=args.timeout,
        max_output_bytes=args.max_output_bytes,
    )


def _cmd_annotate(args: argparse.Namespace) -> int:
    limits = _build_limits(args)
    cache_dir = None if args.no_cache else args.cache_dir
    kwargs = dict(
        targets=args.target or None,
        range=args.range,
        limits=limits,
        coqc=args.coqc,
        use_cache=not args.no_cache,
    )
    if cache_dir is not None:
        from .cache import PrefixCache

        kwargs["cache"] = PrefixCache(cache_dir=cache_dir)
    try:
        if args.path == "-":
            source = sys.stdin.read()
            report = analyze_source(source, source_path="<stdin>", **kwargs)
        else:
            report = analyze_file(args.path, **kwargs)
    except CoverageLimitError as exc:
        print(json.dumps({"error": "limit_exceeded", "message": str(exc)},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    else:
        output = format_text_report(report)
    if args.output:
        write_report(report, args.output) if args.format == "json" else Path(args.output).write_text(
            output, encoding="utf-8"
        )
        if not args.quiet:
            print(f"Wrote {args.format} report to {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(output)
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    serve_service(
        host=args.host,
        port=args.port,
        cache_dir=args.cache_dir,
        coqc=args.coqc,
        max_request_bytes=args.max_request_bytes,
    )
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    result = run_demo(verbose=not args.quiet, cache_dir=args.cache_dir)
    return 0 if result["ok"] else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    course_dir = Path(args.course_dir) if args.course_dir else Path(__file__).resolve().parent.parent / "course"
    result = run_independent_verification(course_dir)
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for check in result["checks"]:
            print(f"[{'PASS' if check['ok'] else 'FAIL'}] {check['name']}: {check['detail']}")
        print("")
        print("INDEPENDENT COQC VERIFICATION:", "ALL PASSED" if result["ok"] else "FAILURES")
    if args.output:
        write_verification_report(result, args.output)
    return 0 if result["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="course_coverage",
        description="Report which Coq declarations this annotation run actually "
                    "checked, where it stopped on error, and which intervals were "
                    "never accessed.",
    )
    parser.add_argument("--version", action="version", version=f"course_coverage {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    ann = sub.add_parser("annotate", help="Annotate one Coq file or stdin and emit coverage JSON/text.")
    ann.add_argument("path", help="Path to a .v file, or '-' to read stdin.")
    ann.add_argument("--target", action="append", default=[],
                     help="Declaration name or Module.qualified.name; repeatable.")
    ann.add_argument("--range", dest="range", default=None,
                     help="Line window as START:END (1-based).")
    ann.add_argument("--format", choices=("json", "text"), default="text")
    ann.add_argument("-o", "--output", default=None, help="Write the report to this file.")
    ann.add_argument("--cache-dir", default=None, help="Directory for content-addressed prefix cache.")
    ann.add_argument("--no-cache", action="store_true", help="Disable the prefix cache.")
    ann.add_argument("--coqc", default=None, help="Explicit coqc executable path.")
    ann.add_argument("--timeout", type=float, default=Limits.timeout_seconds,
                     help="Per coqc run timeout seconds.")
    ann.add_argument("--max-source-bytes", type=int, default=Limits.max_source_bytes)
    ann.add_argument("--max-commands", type=int, default=Limits.max_commands)
    ann.add_argument("--max-output-bytes", type=int, default=Limits.max_output_bytes)
    ann.add_argument("--quiet", action="store_true")
    ann.set_defaults(func=_cmd_annotate)

    serve = sub.add_parser("serve", help="Run the bounded loopback annotation HTTP service.")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--cache-dir", default=None)
    serve.add_argument("--coqc", default=None)
    serve.add_argument("--max-request-bytes", type=int, default=Limits.max_request_bytes)
    serve.set_defaults(func=_cmd_serve)

    demo = sub.add_parser("demo", help="Run all task scenarios end-to-end with assertions.")
    demo.add_argument("--cache-dir", default=None)
    demo.add_argument("--quiet", action="store_true")
    demo.set_defaults(func=_cmd_demo)

    verify = sub.add_parser("verify", help="Independent coqc compilation checks of the course files.")
    verify.add_argument("course_dir", nargs="?", default=None)
    verify.add_argument("--format", choices=("json", "text"), default="text")
    verify.add_argument("-o", "--output", default=None)
    verify.set_defaults(func=_cmd_verify)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)
