"""assetdeck CLI. `--home` exists for tests and portable installs."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.scanner import ADAPTERS, scan
from assetdeck.core.settings import SettingsError, load_settings, save_settings
from assetdeck.core.surgery import SurgeryError
from assetdeck.core.transfer import (
    build_plan, dest_container_warnings, execute_plan, execute_writes, TransferError)
from assetdeck.core.provenance import ProvenanceStore, instance_identity
from assetdeck.core.status import compute_status, reconcile, Badge
from assetdeck.core.translate import from_ir, to_ir


def main(argv: list[str] | None = None) -> int:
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


def _writes_only_the_source_file(ws, source) -> bool:
    """Mirrors build_plan's same-file refusal for the IR path: true when
    every destination path a translation wants to write collapses onto the
    source's own path -- the single dest file equals source.path for the
    file-shaped kinds, or (for a skill's multi-file WriteSet, since skill
    translation never renames) every dest file lands inside source.path
    when source.path is itself a directory."""
    if not ws.files:
        return False
    src = source.path.resolve()
    if src.is_dir():
        return all(p.resolve() == src or src in p.resolve().parents
                  for p in ws.files)
    return all(p.resolve() == src for p in ws.files)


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
    if _writes_only_the_source_file(ws, source):
        print("error: source and destination are the same file",
              file=sys.stderr)
        return 2
    for line in ws.report.lines():
        print(f"note: {line}")
    dest_paths = sorted(ws.files, key=lambda p: p.as_posix())
    warnings: list[str] = []
    for dest in dest_paths:
        print(f"write: {dest}")
        if dest.exists():
            warnings.append(f"{dest}: destination exists and will be overwritten")
    warnings.extend(dest_container_warnings(dest_container))
    adapter_warnings: list[str] = []
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=args.home)
        if target not in adapter.emits:
            continue
        for dest in dest_paths:
            adapter_warnings.extend(
                adapter.dest_warnings(ws.dest_kind, dest, dest_container))
    warnings.extend(dict.fromkeys(adapter_warnings))
    for w in warnings:
        print(f"warning: {w}")
    if not args.yes:
        print("dry run — pass --yes to execute")
        return 0
    store = ProvenanceStore(home=args.home)
    try:
        result = execute_writes(ws.files, store=None, preimages=ws.preimages)
        if not result.ok:
            print(f"error: {result.error}", file=sys.stderr)
            return 1
        dest_inst = _discover_dest_instance(ws, dest_container, target, args.home)
        if dest_inst is None:
            print("warning: could not locate written destination asset — "
                  "provenance not recorded", file=sys.stderr)
        else:
            store.record_operation(
                "translate", instance_identity(source),
                instance_identity(dest_inst), dest_inst.content_hash, warnings)
            store.record_deployment(
                instance_identity(dest_inst), dest_inst.content_hash)
    finally:
        store.close()
    print("done")
    return 0


def _discover_dest_instance(ws, dest_container: Container, target: Framework,
                            home: Path | None) -> AssetInstance | None:
    """Re-scan the destination container to find the instance a writer just
    wrote (identified by the kind/name it stamped on the WriteSet), so
    provenance is recorded under the SAME identity `status`/`ls` will later
    compute — never a CLI-side guess at kind, name, or hash scheme."""
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        discovered = adapter.discover(dest_container)
        for inst in discovered.instances:
            if (inst.kind == ws.dest_kind and inst.name == ws.dest_name
                    and target in inst.frameworks):
                return inst
    return None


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
        from assetdeck.core.provenance import instance_identity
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


if __name__ == "__main__":
    raise SystemExit(main())
