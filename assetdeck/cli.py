"""assetdeck CLI. `--home` exists for tests and portable installs."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from assetdeck.core.model import AssetKind
from assetdeck.core.scanner import scan
from assetdeck.core.settings import Settings, SettingsError, load_settings, save_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="assetdeck")
    parser.add_argument("--home", type=Path, default=None,
                        help="override home directory (default: your user home)")
    sub = parser.add_subparsers(dest="command", required=True)

    roots_p = sub.add_parser("roots", help="show or add scan roots")
    roots_p.add_argument("--add", type=Path, default=None, metavar="PATH")

    ls_p = sub.add_parser("ls", help="scan and list every asset")
    ls_p.add_argument("--kind", choices=[k.value for k in AssetKind], default=None)

    args = parser.parse_args(argv)
    try:
        if args.command == "roots":
            return _cmd_roots(args)
        return _cmd_ls(args)
    except SettingsError as e:
        print(f"error: bad assetdeck config — {e}", file=sys.stderr)
        return 1


def _cmd_roots(args: argparse.Namespace) -> int:
    settings = load_settings(home=args.home)
    if args.add is not None:
        root = args.add.resolve()
        if root not in settings.roots:
            settings.roots.append(root)
            save_settings(settings, home=args.home)
    for root in settings.roots:
        print(root)
    return 0


def _cmd_ls(args: argparse.Namespace) -> int:
    settings = load_settings(home=args.home)
    if not settings.roots:
        print("no scan roots configured — add one with: assetdeck roots --add PATH",
              file=sys.stderr)
    result = scan(settings.roots, home=args.home)
    for inst in result.instances:
        if args.kind and inst.kind.value != args.kind:
            continue
        frameworks = "+".join(sorted(f.value for f in inst.frameworks))
        print(f"{inst.container.label}\t{frameworks}\t{inst.kind.value}"
              f"\t{inst.name}\t{inst.content_hash[:8]}")
    for notice in result.notices:
        print(f"notice: {notice}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
