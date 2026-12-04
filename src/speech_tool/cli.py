from __future__ import annotations

import argparse
import atexit
import json
import logging
import os
import sys
import threading
from pathlib import Path

import uvicorn

from speech_tool.app import create_app
from speech_tool.browser import activate_browser
from speech_tool.config import DEFAULT_PORT, context_hub_dir, data_dir
from speech_tool.pipeline import Pipeline
from speech_tool.runtime import clear_pid_file, replace_existing, wait_healthy
from speech_tool.store import EventStore

log = logging.getLogger("speech_tool")

_SUBCOMMANDS = {
    "serve",
    "mcp",
    "reindex",
    "sync-rules",
    "setup-agents",
    "import-chatgpt",
    "distill",
    "revert-context",
    "telemetry",
}


def _install_signals() -> None:
    atexit.register(clear_pid_file)


def _cmd_serve(args: argparse.Namespace) -> None:
    from speech_tool.logging_setup import configure_logging, log_startup

    configure_logging(role="server")
    log_startup(role="server")
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir

    _install_signals()
    if args.no_replace:
        from speech_tool.runtime import pids_listening

        existing = pids_listening(args.port)
        if existing:
            print(f"Already running on port {args.port}: {existing}", file=sys.stderr)
            raise SystemExit(1)
    else:
        killed = replace_existing(args.port)
        if killed:
            log.info("Replaced previous instance(s): %s", killed)

    store = EventStore(data_dir())
    pipeline = Pipeline(store, auto_start=True)
    if not args.no_warmup:
        # Use the same executor as transcription: no simultaneous model loads,
        # and HTTP capture becomes available before the model is ready.
        pipeline._asr_pool.submit(pipeline.warmup_asr)
    app = create_app(store, pipeline)

    if not args.no_open:
        def _open() -> None:
            try:
                wait_healthy(args.port)
                activate_browser(args.port)
            except Exception:
                log.exception("Could not open the browser")

        threading.Thread(target=_open, daemon=True).start()

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
        access_log=False,
        timeout_graceful_shutdown=1,
    )
    uvicorn.Server(config).run()


def _cmd_mcp(args: argparse.Namespace) -> None:
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir
    if args.hub_dir:
        os.environ["SPEECH_TOOL_CONTEXT_HUB"] = args.hub_dir
    from speech_tool.context_hub import ContextHub
    from speech_tool.mcp_server import SpeechContextMcpServer

    store = EventStore(data_dir())
    hub = ContextHub(context_hub_dir(), index=store.index)
    server = SpeechContextMcpServer(store, hub)
    server.serve_stdio()


def _cmd_reindex(args: argparse.Namespace) -> None:
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir
    if args.hub_dir:
        os.environ["SPEECH_TOOL_CONTEXT_HUB"] = args.hub_dir
    from speech_tool.context_hub import ContextHub

    store = EventStore(data_dir())
    store_counts = store.index.rebuild_from_store(store)
    hub = ContextHub(context_hub_dir(), index=store.index)
    hub_count = hub.sync_index(store.index)
    print(json.dumps({"store": store_counts, "hub_docs": hub_count}, indent=2))


def _cmd_sync_rules(args: argparse.Namespace) -> None:
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir
    if args.hub_dir:
        os.environ["SPEECH_TOOL_CONTEXT_HUB"] = args.hub_dir
    from speech_tool.agent_sync import sync_agent_rules
    from speech_tool.context_hub import ContextHub

    hub = ContextHub(context_hub_dir())
    hub.ensure_initialized()
    results = sync_agent_rules(
        hub,
        apply=bool(args.apply),
        create_parents=bool(args.create_parents),
    )
    print(json.dumps({"apply": bool(args.apply), "targets": results}, indent=2))


def _cmd_setup_agents(args: argparse.Namespace) -> None:
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir
    if args.hub_dir:
        os.environ["SPEECH_TOOL_CONTEXT_HUB"] = args.hub_dir
    from speech_tool.agent_sync import render_agent_mcp_instructions, sync_agent_rules
    from speech_tool.context_hub import ContextHub

    hub = ContextHub(context_hub_dir())
    hub.ensure_initialized()
    sync_results = sync_agent_rules(
        hub,
        apply=bool(args.apply),
        create_parents=bool(args.create_parents),
    )
    snippets = render_agent_mcp_instructions(
        data_root=data_dir(),
        hub_root=hub.root,
    )
    print(
        json.dumps(
            {
                "hub_root": str(hub.root),
                "apply": bool(args.apply),
                "rule_sync": sync_results,
                "mcp_config": snippets,
            },
            indent=2,
        )
    )


def _cmd_import_chatgpt(args: argparse.Namespace) -> None:
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir
    if args.hub_dir:
        os.environ["SPEECH_TOOL_CONTEXT_HUB"] = args.hub_dir
    from speech_tool.agent_sync import sync_agent_rules
    from speech_tool.chatgpt_import import import_chatgpt_export
    from speech_tool.context_hub import ContextHub
    from speech_tool.llm import OpenCodeGoClient, resolve_opencode_api_key

    store = EventStore(data_dir())
    hub = ContextHub(context_hub_dir(), index=store.index)
    client = (
        OpenCodeGoClient()
        if (not args.no_distill and resolve_opencode_api_key())
        else None
    )
    result = import_chatgpt_export(
        Path(args.export_path),
        index=store.index,
        hub=hub,
        llm_client=client,
        apply=bool(args.apply),
        distill=not args.no_distill,
        since_iso=args.since,
        min_turns=args.min_turns,
        limit=args.limit,
    )
    if args.apply and result.get("profile_updated"):
        result["synced_agents"] = sync_agent_rules(hub, apply=True)
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _cmd_distill(args: argparse.Namespace) -> None:
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir
    if args.hub_dir:
        os.environ["SPEECH_TOOL_CONTEXT_HUB"] = args.hub_dir
    from speech_tool.context_hub import ContextHub
    from speech_tool.llm import OpenCodeGoClient, resolve_opencode_api_key

    store = EventStore(data_dir())
    hub = ContextHub(context_hub_dir(), index=store.index)
    client = OpenCodeGoClient() if resolve_opencode_api_key() else None
    result = hub.distill_session(store, args.session_id, llm_client=client)
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _cmd_revert_context(args: argparse.Namespace) -> None:
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir
    if args.hub_dir:
        os.environ["SPEECH_TOOL_CONTEXT_HUB"] = args.hub_dir
    from speech_tool.agent_sync import sync_agent_rules
    from speech_tool.context_hub import ContextHub

    store = EventStore(data_dir())
    hub = ContextHub(context_hub_dir(), index=store.index)
    res = hub.revert_commit(args.commit_sha)
    res["synced_agents"] = sync_agent_rules(hub, apply=True)
    print(json.dumps(res, indent=2, ensure_ascii=False))


def _cmd_telemetry(args: argparse.Namespace) -> None:
    if args.data_dir:
        os.environ["SPEECH_TOOL_DATA_DIR"] = args.data_dir
    from speech_tool.telemetry import DeploymentLog, format_summary_text

    dlog = DeploymentLog(log_dir=data_dir() / "runtime" / "logs")
    if args.recent and args.recent > 0:
        entries = dlog.recent(
            limit=args.recent,
            kind=args.kind,
            level=args.level,
            source=args.source,
            release_id=args.release,
        )
        if args.as_json:
            print(json.dumps({"entries": entries}, indent=2, ensure_ascii=False))
        else:
            if not entries:
                print("No matching deployment log entries.")
                return
            for item in entries:
                meta = item.get("meta") or {}
                meta_str = " ".join(f"{k}={v}" for k, v in meta.items() if v is not None)
                print(
                    f"{str(item.get('ts', ''))[:19]} [{item.get('level', 'info').upper()}] "
                    f"{item.get('source')}.{item.get('kind')}:{item.get('name')} "
                    f"rel={item.get('release_id')} {meta_str}".strip()
                )
        return
    summary = dlog.summarize(days=args.days, release_id=args.release)
    if args.as_json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(format_summary_text(summary))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Speech Tool")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="Run the local HTTP server (default)")
    p_serve.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("SPEECH_TOOL_PORT", DEFAULT_PORT)),
    )
    p_serve.add_argument("--data-dir", default=None)
    p_serve.add_argument("--no-open", action="store_true")
    p_serve.add_argument("--no-warmup", action="store_true")
    p_serve.add_argument(
        "--no-replace",
        action="store_true",
        help="Fail if another instance is already running instead of replacing it",
    )
    p_serve.set_defaults(handler=_cmd_serve)

    p_mcp = sub.add_parser("mcp", help="Run localhost stdio MCP server for coding agents")
    p_mcp.add_argument("--data-dir", default=None)
    p_mcp.add_argument("--hub-dir", default=None)
    p_mcp.set_defaults(handler=_cmd_mcp)

    p_reindex = sub.add_parser("reindex", help="Rebuild derived SQLite FTS5 index from files")
    p_reindex.add_argument("--data-dir", default=None)
    p_reindex.add_argument("--hub-dir", default=None)
    p_reindex.set_defaults(handler=_cmd_reindex)

    p_sync = sub.add_parser("sync-rules", help="Sync personal profile block to agent rules")
    p_sync.add_argument("--data-dir", default=None)
    p_sync.add_argument("--hub-dir", default=None)
    p_sync.add_argument("--apply", action="store_true")
    p_sync.add_argument("--create-parents", action="store_true")
    p_sync.set_defaults(handler=_cmd_sync_rules)

    p_setup = sub.add_parser(
        "setup-agents",
        help="Initialize Personal Context Hub, print MCP configs, and sync rules",
    )
    p_setup.add_argument("--data-dir", default=None)
    p_setup.add_argument("--hub-dir", default=None)
    p_setup.add_argument("--apply", action="store_true")
    p_setup.add_argument("--create-parents", action="store_true")
    p_setup.set_defaults(handler=_cmd_setup_agents)

    p_cgpt = sub.add_parser(
        "import-chatgpt",
        help="Import and distill an official ChatGPT Data Export (.zip or conversations.json)",
    )
    p_cgpt.add_argument("export_path", help="Path to export.zip or conversations.json")
    p_cgpt.add_argument("--data-dir", default=None)
    p_cgpt.add_argument("--hub-dir", default=None)
    p_cgpt.add_argument("--apply", action="store_true", help="Write to index and hub (dry-run by default)")
    p_cgpt.add_argument("--no-distill", action="store_true", help="Index locally only without calling LLM")
    p_cgpt.add_argument("--since", default=None, help="Only import chats updated on/after YYYY-MM-DD")
    p_cgpt.add_argument("--min-turns", type=int, default=2)
    p_cgpt.add_argument("--limit", type=int, default=100)
    p_cgpt.set_defaults(handler=_cmd_import_chatgpt)

    p_distill = sub.add_parser("distill", help="Distill a recorded session into the Personal Context Hub")
    p_distill.add_argument("session_id")
    p_distill.add_argument("--data-dir", default=None)
    p_distill.add_argument("--hub-dir", default=None)
    p_distill.set_defaults(handler=_cmd_distill)

    p_rev = sub.add_parser("revert-context", help="Git-revert a commit in the Personal Context Hub")
    p_rev.add_argument("commit_sha")
    p_rev.add_argument("--data-dir", default=None)
    p_rev.add_argument("--hub-dir", default=None)
    p_rev.set_defaults(handler=_cmd_revert_context)

    p_tel = sub.add_parser(
        "telemetry",
        help="Summarize active deployment actions, releases, and error hotspots for product iteration",
    )
    p_tel.add_argument("--data-dir", default=None)
    p_tel.add_argument("--days", type=float, default=7.0, help="Lookback window in days (default: 7)")
    p_tel.add_argument("--release", default=None, help="Filter to a specific release_id")
    p_tel.add_argument("--recent", type=int, default=0, help="Show the latest N raw activity entries")
    p_tel.add_argument("--kind", default=None, choices=["action", "error", "deploy", "metric"])
    p_tel.add_argument("--level", default=None, choices=["info", "warning", "error"])
    p_tel.add_argument("--source", default=None, choices=["client", "server", "pipeline", "deploy"])
    p_tel.add_argument("--json", action="store_true", dest="as_json", help="Emit structured JSON")
    p_tel.set_defaults(handler=_cmd_telemetry)

    return parser


def main(argv: list[str] | None = None) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Preserve default `speech-tool --port ...` invocation without explicit `serve`.
    if not raw_argv or raw_argv[0] not in _SUBCOMMANDS and raw_argv[0] not in {"-h", "--help"}:
        raw_argv = ["serve", *raw_argv]
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        raise SystemExit(2)
    handler(args)


if __name__ == "__main__":
    main()
