"""assetdeck CLI. `--home` exists for tests and portable installs."""
from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser
from pathlib import Path

from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetKind, Container, Framework
from assetdeck.core.record import provenance_record_translation
from assetdeck.core.scanner import scan
from assetdeck.core.settings import SettingsError, load_settings, save_settings
from assetdeck.core.surgery import SurgeryError
from assetdeck.core.transfer import (
    build_plan, execute_plan, TransferError, translate_dest_warnings,
    writes_only_source_file)
from assetdeck.core.provenance import ProvenanceStore, instance_identity
from assetdeck.core.status import compute_status, reconcile, Badge
from assetdeck.core.translate import from_ir, to_ir
from assetdeck.web.api import create_app


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="assetdeck")
    parser.add_argument("--home", type=Path, default=None,
                        help="override home directory (default: your user home)")
    sub = parser.add_subparsers(dest="command", required=True)

    roots_p = sub.add_parser("roots", help="show or add scan roots")
    roots_p.add_argument("--add", type=Path, default=None, metavar="PATH")

    ls_p = sub.add_parser("ls", help="scan and list every asset")
    ls_p.add_argument("--kind", choices=[k.value for k in AssetKind], default=None)

    kinds = [k.value for k in AssetKind]
    cp_p = sub.add_parser("cp", help="copy or move a file-shaped asset")
    cp_p.add_argument("kind", choices=kinds)
    cp_p.add_argument("name")
    cp_p.add_argument("--from", required=True, dest="src")
    cp_p.add_argument("--to", required=True)
    cp_p.add_argument("--framework", choices=[f.value for f in Framework], default=None)
    cp_p.add_argument("--move", action="store_true")
    cp_p.add_argument("--yes", action="store_true")

    frameworks = [f.value for f in Framework]
    translate_p = sub.add_parser("translate", help="translate an asset across frameworks")
    translate_p.add_argument("kind", choices=kinds)
    translate_p.add_argument("name")
    translate_p.add_argument("--from", required=True, dest="src")
    translate_p.add_argument("--to", required=True)
    translate_p.add_argument("--to-framework", required=True, choices=frameworks)
    translate_p.add_argument("--framework", choices=frameworks, default=None)
    translate_p.add_argument("--yes", action="store_true")

    status_p = sub.add_parser("status", help="drift and provenance overview")
    status_p.add_argument("--kind", choices=kinds, default=None)

    adopt_p = sub.add_parser("adopt", help="track an existing copy as deployed")
    adopt_p.add_argument("kind", choices=kinds)
    adopt_p.add_argument("name")
    adopt_p.add_argument("--at", required=True)
    adopt_p.add_argument("--framework", choices=[f.value for f in Framework], default=None)

    serve_p = sub.add_parser("serve", help="run the local web GUI")
    serve_p.add_argument("--port", type=int, default=None,
                         help="override the configured port")
    serve_p.add_argument("--no-browser", action="store_true",
                         help="don't open a browser tab on startup")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "roots":
            return _cmd_roots(args)
        elif args.command == "ls":
            return _cmd_ls(args)
        elif args.command == "cp":
            return _cmd_cp(args)
        elif args.command == "translate":
            return _cmd_translate(args)
        elif args.command == "status":
            return _cmd_status(args)
        elif args.command == "adopt":
            return _cmd_adopt(args)
        elif args.command == "serve":
            return _cmd_serve(args)
    except SettingsError as e:
        print(f"error: bad assetdeck config — {e}", file=sys.stderr)
        return 1


def _container(value: str, home: Path | None) -> Container:
    if value == "global":
        return Container.global_scope()
    return Container.repo(Path(value))


def _find_instance(args, kind, name, container):
    settings = load_settings(home=args.home)
    result = scan(settings.roots, home=args.home)
    matches = [i for i in result.instances
               if i.kind.value == kind and i.name == name
               and i.container == container]
    if args.framework:
        matches = [i for i in matches
                   if Framework(args.framework) in i.frameworks]
    return matches


def _cmd_cp(args) -> int:
    src_container = _container(args.src, args.home)
    matches = _find_instance(args, args.kind, args.name, src_container)
    if len(matches) != 1:
        if not matches:
            print(f"error: no matching asset {args.kind} '{args.name}' at "
                  f"{args.src}", file=sys.stderr)
        else:
            print("error: ambiguous — pass --framework. candidates:",
                  file=sys.stderr)
            for m in matches:
                print(f"  {'+'.join(sorted(f.value for f in m.frameworks))}",
                      file=sys.stderr)
        return 2
    try:
        plan = build_plan(matches[0], _container(args.to, args.home),
                          move=args.move, home=args.home)
    except TransferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for action in plan.actions:
        print(f"{action.op}: {action.dest_path}")
    for w in plan.warnings:
        print(f"warning: {w}")
    if not args.yes:
        print("dry run — pass --yes to execute")
        return 0
    store = ProvenanceStore(home=args.home)
    try:
        result = execute_plan(plan, store=store, home=args.home)
    finally:
        store.close()
    if not result.ok:
        print(f"error: {result.error}", file=sys.stderr)
        return 1
    print("done")
    return 0


def _cmd_translate(args) -> int:
    src_container = _container(args.src, args.home)
    matches = _find_instance(args, args.kind, args.name, src_container)
    if len(matches) != 1:
        if not matches:
            print(f"error: no matching asset {args.kind} '{args.name}' at "
                  f"{args.src}", file=sys.stderr)
        else:
            print("error: ambiguous — pass --framework. candidates:",
                  file=sys.stderr)
            for m in matches:
                print(f"  {'+'.join(sorted(f.value for f in m.frameworks))}",
                      file=sys.stderr)
        return 2
    source = matches[0]
    dest_container = _container(args.to, args.home)
    target = Framework(args.to_framework)
    try:
        ws = from_ir(to_ir(source, home=args.home), target, dest_container,
                     home=args.home)
    except (TranslationError, SurgeryError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if writes_only_source_file(ws, source):
        print("error: source and destination are the same file",
              file=sys.stderr)
        return 2
    for line in ws.report.lines():
        print(f"note: {line}")
    dest_paths = sorted(ws.files, key=lambda p: p.as_posix())
    for dest in dest_paths:
        print(f"write: {dest}")
    warnings = translate_dest_warnings(ws, dest_paths, dest_container, target, args.home)
    for w in warnings:
        print(f"warning: {w}")
    if not args.yes:
        print("dry run — pass --yes to execute")
        return 0
    store = ProvenanceStore(home=args.home)
    try:
        result = provenance_record_translation(
            ws, source, dest_container, target, warnings, store, home=args.home)
        if not result.ok:
            print(f"error: {result.error}", file=sys.stderr)
            return 1
        if result.discovery_warning:
            print(f"warning: {result.discovery_warning}", file=sys.stderr)
    finally:
        store.close()
    print("done")
    return 0


def _cmd_status(args) -> int:
    settings = load_settings(home=args.home)
    result = scan(settings.roots, home=args.home)
    store = ProvenanceStore(home=args.home)
    try:
        reconcile(result, store)
        for group in compute_status(result, store):
            if args.kind and group.kind.value != args.kind:
                continue
            interesting = (len(group.statuses) > 1 or
                           any(s.badge is not Badge.UNTRACKED
                               for s in group.statuses))
            if not interesting:
                continue
            sync = "in-sync" if group.in_sync else "DRIFT"
            print(f"{group.kind.value}\t{group.name}\t{sync}")
            for s in group.statuses:
                print(f"  {s.instance.container.label}\t{s.badge.value}"
                      f"\t{s.instance.content_hash[:8]}")
    finally:
        store.close()
    return 0


def _cmd_adopt(args) -> int:
    container = _container(args.at, args.home)
    matches = _find_instance(args, args.kind, args.name, container)
    if len(matches) != 1:
        print(f"error: no matching asset {args.kind} '{args.name}' at {args.at}"
              if not matches else "error: ambiguous — pass --framework",
              file=sys.stderr)
        return 2
    store = ProvenanceStore(home=args.home)
    try:
        store.record_deployment(instance_identity(matches[0]),
                                matches[0].content_hash)
        store.record_operation("adopt", "manual", instance_identity(matches[0]),
                               matches[0].content_hash, [])
    finally:
        store.close()
    print("adopted")
    return 0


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


def _build_server_config(args: argparse.Namespace):
    """Pure wiring, no uvicorn.run — the seam _cmd_serve calls through, so
    tests can assert what serve *would* launch without binding a port."""
    settings = load_settings(home=args.home)
    app = create_app(args.home)
    host = "127.0.0.1"
    port = args.port if args.port is not None else settings.port
    open_browser = not args.no_browser
    return app, host, port, open_browser


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    app, host, port, open_browser = _build_server_config(args)
    if open_browser:
        def _open():
            time.sleep(1.0)
            webbrowser.open(f"http://{host}:{port}/")
        threading.Thread(target=_open, daemon=True).start()
    uvicorn.run(app, host=host, port=port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
