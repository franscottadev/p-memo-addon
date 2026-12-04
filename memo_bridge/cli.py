"""memo-bridge command line."""
from __future__ import annotations

import argparse
import sys
import time
from typing import Optional

from . import __version__, audit, config, export, ingest, inbox, memo_cli, projects as proj
from .vault import UNSCOPED, iter_memories, slug

INSTRUCTIONS = """\
Paste this into the ChatGPT Project / GPT instructions and the Claude Project instructions
(with the Google Drive connector enabled):

  Before answering anything about the user, read `memo-share/CORE.md` in Google Drive and follow its rules.
  To use memories from another project, list the options in `memo-share/PROJECTS.md`, ask the user which
  one, then create the request file described in CORE.md. To remember something, create one new note
  file in `memo-share/inbox/` (never edit or delete existing files).
"""


def _cfg() -> config.Config:
    return config.load()


def cmd_init(a) -> int:
    path = config.save_config(a.vault, a.share_root)
    cfg = _cfg()
    ingest.ensure_dirs(cfg)
    res = export.run_export(cfg)
    print(f"config:      {path}")
    print(f"vault:       {cfg.vault}")
    print(f"share root:  {cfg.share_root}")
    if "CloudStorage" not in str(cfg.share_root):
        print("WARNING: Google Drive for Desktop folder not found; using a local folder (not synced).")
        print("         Install Google Drive for Desktop, then re-run: memo-bridge init")
    print(f"exported:    {res['changed']} files written (CORE.md = protocol only; PROJECTS.md catalog NOT published yet)")
    names = sorted({m.project for m in iter_memories(cfg.vault)} - {UNSCOPED})
    print(f"\n{len(names)} projects found. Project NAMES go to Drive once you confirm. Hide private/client ones first:")
    print("  memo-bridge projects list")
    print("  memo-bridge projects hide <name>      # never listed, never shareable")
    print("  memo-bridge projects confirm          # publish the catalog")
    print()
    print(INSTRUCTIONS)
    return 0


def cmd_status(a) -> int:
    cfg = _cfg()
    projects = proj.load(cfg)
    names = {m.project for m in iter_memories(cfg.vault)} - {UNSCOPED}
    print(f"memo-bridge {__version__}  {'PAUSED' if cfg.paused_flag.exists() else 'active'}")
    print(f"vault: {cfg.vault}\nshare: {cfg.share_root}")
    print(f"projects: {len(names)} known, shared={proj.shared_names(projects)}")
    print(f"staging pending: {len(inbox.list_staging(cfg))}")
    return 0


def cmd_projects(a) -> int:
    cfg = _cfg()
    projects = proj.load(cfg)
    if a.action == "list":
        counts: dict = {}
        for m in iter_memories(cfg.vault):
            counts[m.project] = counts.get(m.project, 0) + 1
        for name in sorted(counts):
            print(f"{proj.state_of(projects, name):11} {counts[name]:5}  {name}")
        return 0
    if a.action == "confirm":
        cfg.state_dir.mkdir(parents=True, exist_ok=True)
        cfg.catalog_confirmed.write_text("1")
        audit.log(cfg, "catalog_confirmed")
        print(export.run_export(cfg))
        return 0
    name = slug(a.name or "")
    known = {m.project for m in iter_memories(cfg.vault)}
    if name not in known:
        print(f"unknown project: {name}", file=sys.stderr)
        return 1
    state = {"share": proj.SHARED, "unshare": proj.NOT_SHARED, "hide": proj.HIDDEN, "unhide": proj.NOT_SHARED}[a.action]
    proj.set_state(cfg, name, state)
    audit.log(cfg, "manual_project", project=name, state=state)
    print(f"{name}: {state}")
    print(export.run_export(cfg))
    return 0


def cmd_export(a) -> int:
    print(export.run_export(_cfg()))
    return 0


def cmd_ingest(a) -> int:
    cfg = _cfg()
    ingest.ensure_dirs(cfg)
    print(ingest.process_requests(cfg), ingest.process_notes(cfg))
    return 0


def cmd_run(a) -> int:
    """One scheduler tick (launchd): ingest, expire TTL, export when needed."""
    cfg = _cfg()
    if cfg.paused_flag.exists():
        return 0
    ingest.ensure_dirs(cfg)
    reqs = ingest.process_requests(cfg)
    notes = ingest.process_notes(cfg)
    expired = proj.expire(cfg)
    try:
        last = float(cfg.last_export_file.read_text())
    except (OSError, ValueError):
        last = 0.0
    dirty = bool(reqs["shared"] or reqs["unshared"] or expired)
    if dirty or time.time() - last > config.EXPORT_EVERY_SECONDS:
        export.run_export(cfg)
        cfg.state_dir.mkdir(parents=True, exist_ok=True)
        cfg.last_export_file.write_text(str(time.time()))
    if notes["saved"]:
        print(f"{len(notes['saved'])} new note(s) in staging: run `memo-bridge inbox`")
    return 0


def cmd_inbox(a) -> int:
    cfg = _cfg()
    if a.action == "list":
        items = inbox.list_staging(cfg)
        if not items:
            print("staging empty")
        for m in items:
            src = next((t for t in m.tags if t.startswith("src:")), "src:?")
            print(f"{m.id[:8]}  {src:12} {m.title}\n          {m.body[:200]!r}")
        return 0
    ok = inbox.accept(cfg, a.id, a.project) if a.action == "accept" else inbox.reject(cfg, a.id)
    print("ok" if ok else "failed (id not found / ambiguous / memo error)")
    return 0 if ok else 1


def cmd_core(a) -> int:
    cfg = _cfg()
    if a.action == "list":
        for m in iter_memories(cfg.vault):
            if export.CORE_TAG in m.tags:
                print(f"{m.id[:8]}  {m.title}")
        return 0
    hits = [m for m in iter_memories(cfg.vault) if a.id and m.id.startswith(a.id)]
    if len(hits) != 1:
        print("id not found / ambiguous", file=sys.stderr)
        return 1
    m = hits[0]
    tags = [t for t in m.tags if t != export.CORE_TAG]
    if a.action == "add":
        tags.append(export.CORE_TAG)
    if not memo_cli.edit_tags(cfg.memo_bin, m.id, tags):
        print("memo edit failed", file=sys.stderr)
        return 1
    audit.log(cfg, "core_" + a.action, id=m.id)
    print(f"{a.action}: {m.title}")
    print(export.run_export(cfg))
    return 0


def cmd_pause(a) -> int:
    cfg = _cfg()
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    if a.resume:
        if cfg.paused_flag.exists():
            cfg.paused_flag.unlink()
        print("resumed")
    else:
        cfg.paused_flag.write_text("1")
        print("paused: export and ingest stopped (files already in Drive stay until you unshare/remove them)")
    return 0


def cmd_instructions(a) -> int:
    print(INSTRUCTIONS)
    return 0


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(prog="memo-bridge")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init"); s.add_argument("--vault"); s.add_argument("--share-root"); s.set_defaults(fn=cmd_init)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    s = sub.add_parser("projects"); s.add_argument("action", choices=["list", "share", "unshare", "hide", "unhide", "confirm"])
    s.add_argument("name", nargs="?"); s.set_defaults(fn=cmd_projects)
    sub.add_parser("export").set_defaults(fn=cmd_export)
    sub.add_parser("ingest").set_defaults(fn=cmd_ingest)
    sub.add_parser("run").set_defaults(fn=cmd_run)
    s = sub.add_parser("inbox"); s.add_argument("action", nargs="?", default="list", choices=["list", "accept", "reject"])
    s.add_argument("id", nargs="?"); s.add_argument("--project"); s.set_defaults(fn=cmd_inbox)
    s = sub.add_parser("core"); s.add_argument("action", choices=["list", "add", "remove"])
    s.add_argument("id", nargs="?"); s.set_defaults(fn=cmd_core)
    s = sub.add_parser("pause"); s.add_argument("--resume", action="store_true"); s.set_defaults(fn=cmd_pause)
    sub.add_parser("instructions").set_defaults(fn=cmd_instructions)
    a = p.parse_args(argv)
    if a.cmd == "inbox" and a.action in ("accept", "reject") and not a.id:
        p.error("inbox accept/reject needs an id")
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
