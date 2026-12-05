"""memo-bridge command line."""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from . import __version__, audit, claude_hook, config, core, doctor, export, ingest, inbox, launchd, projects as proj
from .vault import UNSCOPED, iter_memories, slug

REPO_URL = "https://github.com/franscottadev/p-memo-addon.git"


def _cfg() -> config.Config:
    return config.load()


def _has_config() -> bool:
    return (config.home() / "config.json").exists()


def cmd_setup(a) -> int:
    from . import wizard
    return wizard.run(a)


def cmd_status(a) -> int:
    cfg = _cfg()
    projects = proj.load(cfg)
    names = {m.project for m in iter_memories(cfg.vault)} - {UNSCOPED}
    print(f"memo-bridge {__version__}  {'PAUSED' if cfg.paused_flag.exists() else 'active'}")
    print(f"vault: {cfg.vault}\nshare: {cfg.share_root}")
    print(f"projects: {len(names)} known, shared={proj.shared_names(projects)}")
    print(f"staging pending: {len(inbox.list_staging(cfg))}")
    return 0


def cmd_doctor(a) -> int:
    try:
        cfg = _cfg() if _has_config() else None
    except SystemExit:
        cfg = None
    checks = doctor.run_checks(cfg)
    print("memo-bridge doctor\n" + doctor.render(checks))
    return 0 if all(c.ok for c in checks) else 1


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
    if name not in {m.project for m in iter_memories(cfg.vault)}:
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
    """One sync pass: ingest, expire TTL, export when needed. Never runs twice at once."""
    import fcntl
    cfg = _cfg()
    if cfg.paused_flag.exists():
        return 0
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    with open(cfg.state_dir / "run.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0  # another pass is already running
        return _run_locked(cfg)


def _run_locked(cfg) -> int:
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


def cmd_tick(a) -> int:
    """Cheap, silent trigger for session starts: runs a sync pass only if the last one is old enough."""
    if not _has_config():
        return 0
    cfg = _cfg()
    if cfg.paused_flag.exists():
        return 0
    stamp = cfg.state_dir / "last_tick"
    try:
        age = time.time() - float(stamp.read_text())
    except (OSError, ValueError):
        age = float("inf")
    if age < a.max_age * 60:
        return 0
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    stamp.write_text(str(time.time()))
    if a.background:
        subprocess.Popen([sys.executable, "-m", "memo_bridge.cli", "run"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        return 0
    return cmd_run(a)


def cmd_hooks(a) -> int:
    fn = {"install": claude_hook.install, "uninstall": claude_hook.uninstall, "status": claude_hook.status}[a.action]
    res = fn()
    msg = {
        "installed": "hook de Claude Code instalado (SessionStart → memo-bridge tick)",
        "already": "ya estaba instalado",
        "removed": "hook de Claude Code quitado",
        "absent": "no hay hook de memo-bridge",
        "no-claude-code": "no encuentro ~/.claude/settings.json (¿Claude Code instalado?)",
        "unreadable": "no pude leer ~/.claude/settings.json: no lo toqué",
    }.get(res, res)
    print(msg)
    return 0 if res not in ("unreadable",) else 1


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
    print("ok" if ok else "failed (not a memo-bridge note / id ambiguous / memo error)")
    return 0 if ok else 1


def cmd_core(a) -> int:
    """CORE.md selection lives in ~/.memo-bridge/core.json. The vault is never modified."""
    cfg = _cfg()
    mems = {m.id: m for m in iter_memories(cfg.vault)}
    if a.action == "list":
        for i in core.load(cfg):
            m = mems.get(i)
            print(f"{i[:8]}  {m.title if m else '(not found)'}")
        return 0
    hits = [i for i in mems if a.id and i.startswith(a.id)]
    if len(hits) != 1:
        print("id not found / ambiguous", file=sys.stderr)
        return 1
    (core.add if a.action == "add" else core.remove)(cfg, hits[0])
    audit.log(cfg, "core_" + a.action, id=hits[0])
    print(f"{a.action}: {mems[hits[0]].title}")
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
    print(export.AGENT_INSTRUCTIONS)
    return 0


def _latest_tag() -> Optional[str]:
    try:
        out = subprocess.run(["git", "ls-remote", "--tags", "--refs", REPO_URL], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    tags = re.findall(r"refs/tags/v(\d+)\.(\d+)\.(\d+)$", out, re.M)
    return "v%d.%d.%d" % max((tuple(map(int, t)) for t in tags)) if tags else None


def cmd_update(a) -> int:
    tag = a.version or _latest_tag()
    if not tag:
        print("no encuentro versiones publicadas", file=sys.stderr)
        return 1
    spec = f"git+{REPO_URL}@{tag if tag.startswith('v') else 'v' + tag}"
    if shutil.which("uv"):
        cmd = ["uv", "tool", "install", "--force", spec]
    elif shutil.which("pipx"):
        cmd = ["pipx", "install", "--force", spec]
    else:
        print("necesito uv o pipx para actualizar", file=sys.stderr)
        return 1
    print("→ " + " ".join(cmd))
    return subprocess.run(cmd).returncode


def _safe_to_delete(target: Path, vault: Optional[Path]) -> bool:
    """Never delete the vault, its parents or children, the home dir or a filesystem root."""
    try:
        t = target.resolve()
    except OSError:
        return False
    if t in (Path("/"), Path.home().resolve()) or len(t.parts) < 3:
        return False
    if vault is not None:
        v = vault.resolve()
        if t == v or t in v.parents or v in t.parents:
            return False
    return True


def _remove_program(p) -> None:
    """Quita el propio comando memo-bridge (uv o pipx) para que desinstalar sea un solo paso."""
    for tool in ("uv", "pipx"):
        exe = shutil.which(tool)
        if not exe:
            continue
        args = [exe, "tool", "uninstall", "memo-bridge"] if tool == "uv" else [exe, "uninstall", "memo-bridge"]
        # desligado: el proceso actual vive dentro del entorno que se va a borrar
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        p.ok("memo-bridge se quita del sistema (en unos segundos el comando deja de existir)")
        return
    p.warn("no encontré uv ni pipx; quita el comando a mano con: pipx uninstall memo-bridge")


def cmd_uninstall(a) -> int:
    from .prompt import Prompter
    p = Prompter(yes=a.yes)
    cfg = _cfg() if _has_config() else None
    removed = launchd.uninstall()
    p.ok("LaunchAgent " + ("desactivado" if removed else "no estaba instalado"))
    if claude_hook.uninstall() == "removed":
        p.ok("hook de Claude Code quitado")
    if cfg and cfg.share_root.name == config.SHARE_DIRNAME and (cfg.share_root / "CORE.md").exists():
        if not _safe_to_delete(cfg.share_root, cfg.vault):
            p.warn("la carpeta compartida coincide con tu vault o lo contiene: no la toco")
        elif p.confirm(f"¿Borro la carpeta compartida {cfg.share_root}? (solo la copia en Drive)", False):
            shutil.rmtree(cfg.share_root)
            p.ok("carpeta compartida borrada")
    if not _safe_to_delete(config.home(), cfg.vault if cfg else None):
        p.warn(f"{config.home()} no es seguro de borrar (vault o carpeta personal): lo dejo")
    elif p.confirm(f"¿Borro la configuración y el estado de memo-bridge ({config.home()})?", True):
        shutil.rmtree(config.home(), ignore_errors=True)
        p.ok("estado borrado")
    p.say("Tu memo y tu vault no se tocaron.")
    _remove_program(p)
    return 0


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(
        prog="memo-bridge",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Comparte tus memorias de memo con ChatGPT y Claude a través de Google Drive.\n"
                    "Tu vault no se modifica: memo-bridge solo lo lee.",
        epilog="uso diario:\n"
               "  memo-bridge              asistente la primera vez, estado después\n"
               "  memo-bridge sync         sincroniza ahora (publica y recoge)\n"
               "  memo-bridge inbox        notas nuevas que esperan tu aprobación\n"
               "  memo-bridge projects list   qué proyectos se comparten\n\n"
               "más ayuda de un comando:  memo-bridge <comando> --help",
    )
    p.add_argument("--version", "-V", action="version", version=f"memo-bridge {__version__}")
    sub = p.add_subparsers(dest="cmd", title="comandos", metavar="<comando>")

    def add(name, help_text, **kw):
        return sub.add_parser(name, help=help_text, description=help_text, **kw)

    s = add("setup", "asistente guiado de configuración (repetible)")
    s.add_argument("--yes", action="store_true", help="no interactivo: acepta los valores por defecto")
    s.add_argument("--vault"); s.add_argument("--share-root")
    s.add_argument("--hide", help="proyectos a ocultar, separados por coma")
    s.add_argument("--confirm-catalog", action="store_true")
    s.add_argument("--no-launchd", action="store_true"); s.add_argument("--no-smoke", action="store_true")
    s.set_defaults(fn=cmd_setup)
    s = add("init", "atajo no interactivo de setup")
    s.add_argument("--vault"); s.add_argument("--share-root")
    s.set_defaults(fn=cmd_setup, yes=True, hide=None, confirm_catalog=False, no_launchd=True, no_smoke=True)
    add("status", "resumen: carpeta, proyectos, notas pendientes").set_defaults(fn=cmd_status)
    add("doctor", "diagnostica la instalación y dice cómo arreglar cada problema").set_defaults(fn=cmd_doctor)
    s = add("sync", "sincroniza ahora: publica a Drive y recoge pedidos y notas nuevas")
    s.set_defaults(fn=cmd_run)
    s = add("run", "igual que sync (nombre usado por el LaunchAgent)"); s.set_defaults(fn=cmd_run)
    s = add("projects", "qué proyectos se comparten: list, share, unshare, hide, unhide, confirm")
    s.add_argument("action", choices=["list", "share", "unshare", "hide", "unhide", "confirm"])
    s.add_argument("name", nargs="?", help="nombre del proyecto"); s.set_defaults(fn=cmd_projects)
    s = add("inbox", "notas de ChatGPT/Claude en cuarentena: list, accept <id>, reject <id>")
    s.add_argument("action", nargs="?", default="list", choices=["list", "accept", "reject"])
    s.add_argument("id", nargs="?"); s.add_argument("--project", help="proyecto destino al aceptar"); s.set_defaults(fn=cmd_inbox)
    s = add("core", "memorias que se publican siempre en CORE.md: list, add <id>, remove <id>")
    s.add_argument("action", choices=["list", "add", "remove"])
    s.add_argument("id", nargs="?"); s.set_defaults(fn=cmd_core)
    s = add("pause", "pausa la sincronización automática (--resume para retomarla)")
    s.add_argument("--resume", action="store_true"); s.set_defaults(fn=cmd_pause)
    add("instructions", "texto para pegar en el Project de ChatGPT o Claude").set_defaults(fn=cmd_instructions)
    add("export", "solo publica a Drive (sin recoger notas)").set_defaults(fn=cmd_export)
    add("ingest", "solo recoge pedidos y notas de Drive (sin publicar)").set_defaults(fn=cmd_ingest)
    s = add("hooks", "hook de Claude Code que sincroniza al abrir sesión: install, uninstall, status")
    s.add_argument("action", choices=["install", "uninstall", "status"]); s.set_defaults(fn=cmd_hooks)
    s = add("tick", "disparador silencioso para inicios de sesión (lo usa el hook)")
    s.add_argument("--max-age", type=int, default=180, help="minutos mínimos desde la última pasada (def. 180)")
    s.add_argument("--background", action="store_true"); s.set_defaults(fn=cmd_tick)
    s = add("update", "actualiza memo-bridge a la última versión publicada")
    s.add_argument("--version", help="versión concreta, p. ej. 0.2.3"); s.set_defaults(fn=cmd_update)
    s = add("uninstall", "lo quita todo (agente, hook, estado, comando); tu vault no se toca")
    s.add_argument("--yes", action="store_true"); s.set_defaults(fn=cmd_uninstall)
    a = p.parse_args(argv)
    if a.cmd is None:  # bare `memo-bridge`: wizard if not configured, status otherwise
        if _has_config():
            return cmd_status(a)
        a = p.parse_args(["setup"])
    if a.cmd == "inbox" and a.action in ("accept", "reject") and not a.id:
        p.error("inbox accept/reject needs an id")
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
