"""Installed entry point: all user operations use the same application service."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="llm-bench", description="Local Inspect benchmark application")
    root.add_argument("--data-dir", type=Path, help="State, logs, prepared assets and registered profiles directory")
    commands = root.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="Prepare pinned assets while online")
    prepare.add_argument("packs", nargs="*", default=["t1"])
    prepare.add_argument("--manifest", type=Path, help="Register a trusted local workflow pack manifest")
    prepare.add_argument("--verifier", action="store_true", help="Build the restricted T2 verifier image")
    run = commands.add_parser("run", help="Execute a registered pack")
    run.add_argument("--pack", default="t1")
    run.add_argument("--provider", help="Registered candidate profile ID (required unless --config is given)")
    run.add_argument("--judge")
    run.add_argument("--mode", choices=["online", "offline"], default="online")
    run.add_argument("--sample-id", action="append", default=[])
    run.add_argument("--repeats", type=int)
    run.add_argument("--max-tokens", type=int, default=None, help="Output token limit (default: the pack's minimum, else 2048)")
    run.add_argument("--timeout", type=float, default=None, help="Request timeout in seconds (default: the pack's minimum, else 120)")
    run.add_argument("--budget", type=float, default=25)
    run.add_argument("--full", action="store_true", help="Explicitly select the full pinned academic split")
    run.add_argument("--preflight", action="store_true", help="Check configuration without starting a run")
    run.add_argument("--config", type=Path, help="Read a RunConfig JSON file")
    resume = commands.add_parser("resume", help="Explicitly resume unfinished samples")
    resume.add_argument("run_id")
    grade = commands.add_parser("grade", help="Regrade saved outputs without creating rollouts")
    grade.add_argument("run_id")
    grade.add_argument("--judge")
    imported = commands.add_parser("import", help="Import a portable archive or T2 submission")
    imported.add_argument("path", type=Path)
    imported.add_argument("--t2", action="store_true")
    imported.add_argument("--image", default=None)
    exported = commands.add_parser("export", help="Export a portable evidence archive")
    exported.add_argument("run_id")
    exported.add_argument("path", nargs="?", type=Path)
    serve = commands.add_parser("serve", help="Launch the personal loopback browser application")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--viewer-port", type=int, default=8766, help="Loopback Inspect viewer port; 0 disables viewer")
    commands.add_parser("list", help="List saved runs")
    commands.add_parser("profiles", help="List registered provider profiles (never credential values)")
    commands.add_parser("packs", help="List registered task packs")
    show = commands.add_parser("show", help="Inspect a saved run")
    show.add_argument("run_id")
    cancel = commands.add_parser("cancel", help="Request cancellation of the active run")
    cancel.add_argument("run_id")
    qualify = commands.add_parser("qualify", help="Qualify a judge profile on a pack's judge controls (plan L-2)")
    qualify.add_argument("--judge", required=True)
    qualify.add_argument("--budget", type=float, required=True, help="Campaign budget in USD for the qualification's judge requests")
    qualify.add_argument("--pack", default="t1")
    qualifications = commands.add_parser("qualifications", help="List judge qualification records")
    qualifications.add_argument("--judge")
    ledger = commands.add_parser("ledger", help="Iteration spend ledger at LLM_BENCH_SPEND_LEDGER")
    actions = ledger.add_subparsers(dest="action", required=True)
    init = actions.add_parser("init", help="Create the ledger with the iteration cap and the unallocatable margin")
    init.add_argument("--cap", type=float, required=True)
    init.add_argument("--margin", type=float, required=True)
    external = actions.add_parser("record-external", help="Record spend made outside the platform's campaign ledgers")
    external.add_argument("--amount", type=float, required=True)
    external.add_argument("--description", required=True)
    external.add_argument("--evidence", required=True, help="Path or reference to the record of that spend")
    close = actions.add_parser("close", help="Close a campaign and return its unspent, unreserved amount")
    close.add_argument("campaign_id")
    raised = actions.add_parser("raise-cap", help="Raise the iteration cap after the owner approves a higher amount")
    raised.add_argument("--cap", type=float, required=True)
    raised.add_argument("--approval", required=True, help="Who approved the new cap and when")
    actions.add_parser("status", help="Show the cap, margin, external spend, allocations, cap changes and complimentary tokens per UTC day")
    return root


def ledger_command(args: argparse.Namespace) -> dict:
    from .budget import IterationLedger
    ledger = IterationLedger.from_environment()
    if ledger is None:
        raise ValueError("Set LLM_BENCH_SPEND_LEDGER to the iteration ledger file")
    if args.action == "init":
        ledger.initialize(args.cap, args.margin)
    elif args.action == "record-external":
        ledger.record_external(args.amount, args.description, args.evidence)
    elif args.action == "close":
        return ledger.close(args.campaign_id)
    elif args.action == "raise-cap":
        ledger.raise_cap(args.cap, args.approval)
    return ledger.status()


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "ledger":
        try:
            print(json.dumps(ledger_command(args), indent=2, allow_nan=False))
            return 0
        except (ValueError, KeyError, OSError, RuntimeError) as exc:
            print(f"llm-bench: {exc}", file=sys.stderr)
            return 2
    from .service import BenchmarkService
    service = BenchmarkService(args.data_dir)
    try:
        if args.command == "serve":
            if args.host not in {"127.0.0.1", "::1", "localhost"}:
                raise ValueError("This personal release binds to loopback only")
            import uvicorn
            from .web import create_app
            if args.viewer_port:
                if args.viewer_port == args.port:
                    raise ValueError("Application and viewer ports must differ")
                service.start_viewer(args.viewer_port)
            uvicorn.run(create_app(service=service), host=args.host, port=args.port, log_level="info")
            return 0
        if args.command == "prepare":
            result = service.prepare(args.packs, manifest=args.manifest, verifier=args.verifier)
        elif args.command == "run":
            config = json.loads(args.config.read_text()) if args.config else {
                "pack_id": args.pack, "provider_id": args.provider, "judge_profile_id": args.judge,
                "mode": args.mode, "sample_ids": args.sample_id, "max_tokens": args.max_tokens,
                "timeout_seconds": args.timeout, "budget_usd": args.budget, "metadata": {"full_dataset": args.full}}
            if not args.config and args.repeats is not None:
                config["repeats"] = args.repeats
            result = service.preflight(config) if args.preflight else service.start(config, background=False)
        elif args.command == "resume":
            result = service.resume(args.run_id, background=False)
        elif args.command == "grade":
            result = service.grade(args.run_id, args.judge, background=False)
        elif args.command == "import":
            result = service.import_t2(args.path, **({"image": args.image} if args.image else {})) if args.t2 else service.import_bundle(args.path)
        elif args.command == "export":
            result = {"path": str(service.export_bundle(args.run_id, args.path))}
        elif args.command == "list":
            result = service.list_runs()
        elif args.command == "profiles":
            result = service.list_profiles()
        elif args.command == "packs":
            result = service.list_packs()
        elif args.command == "show":
            result = service.get_run(args.run_id)
        elif args.command == "cancel":
            result = service.cancel(args.run_id)
        elif args.command == "qualify":
            result = service.qualify(args.judge, args.budget, args.pack)
        elif args.command == "qualifications":
            result = service.list_qualifications(args.judge)
        else:
            raise ValueError("Unsupported command")
        print(json.dumps(result, indent=2, default=str, allow_nan=False))
        return 1 if isinstance(result, dict) and (result.get("ok") is False or result.get("status") in {"failed", "infrastructure_failure", "budget_stopped"}) else 0
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        print(f"llm-bench: {exc}", file=sys.stderr)
        return 2
    finally:
        service.close()


if __name__ == "__main__":
    raise SystemExit(main())
