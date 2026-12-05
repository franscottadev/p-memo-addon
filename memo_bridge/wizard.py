"""`memo-bridge setup`: guided, idempotent, read-only on the vault."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

from . import claude_hook, config, core, doctor, drive, export, inbox, ingest, launchd, projects as proj
from .prompt import Prompter
from .redact import redact
from .vault import UNSCOPED, iter_memories

TOTAL = 7
TEST_NOTE = "claude-setup-test.md"


def _count_projects(vault: Path) -> dict:
    counts: dict = {}
    for m in iter_memories(vault):
        counts[m.project] = counts.get(m.project, 0) + 1
    return counts


def _find_memo() -> Optional[str]:
    found = shutil.which("memo")
    if found:
        return found
    cand = Path.home() / ".local" / "bin" / "memo"
    return str(cand) if cand.exists() else None


def step_memo(p: Prompter, a) -> Optional[tuple]:
    p.step(1, TOTAL, "Conectar con tu memo")
    memo_bin = _find_memo()
    if not memo_bin:
        p.fail("memo no está instalado. Instálalo primero:")
        p.say("curl -fsSL https://raw.githubusercontent.com/jagoff/memo/v4.16.0/install.sh | bash")
        return None
    ver = doctor.memo_version(memo_bin)
    if ver is None:
        p.fail(f"`{memo_bin} --version` no respondió")
        return None
    vault = Path(a.vault).expanduser() if a.vault else config.detect_vault(memo_bin)
    if vault is None or not vault.is_dir():
        vault = Path(p.ask("No encuentro tu vault. Ruta", "")).expanduser()
        if not vault.is_dir():
            p.fail("esa ruta no existe")
            return None
    total = sum(_count_projects(vault).values())
    p.ok(f"memo {'.'.join(map(str, ver))} · {total} memorias en {vault}")
    if ver < doctor.MIN_MEMO:
        p.warn("memo < 4.16.0: no está probado con esta versión")
    p.say("Me acoplo a tu vault tal cual. Solo lo leo: no borro ni modifico tus memorias.")
    return memo_bin, vault


def step_drive(p: Prompter, a) -> Path:
    p.step(2, TOTAL, "Google Drive")
    if a.share_root:
        root = Path(a.share_root).expanduser()
        p.ok(f"carpeta indicada: {root}")
        return root
    roots = drive.roots()
    while not roots:
        p.warn("No encuentro Google Drive for Desktop (carpeta en ~/Library/CloudStorage).")
        if not p.interactive:
            p.warn("Sigo con una carpeta local (no sincroniza). Instala Drive y vuelve a correr setup.")
            break
        options = []
        if drive.have_brew():
            options.append("Instalarlo ahora (brew install --cask google-drive)")
        options += ["Abrir la página de descarga", "Seguir sin Drive (carpeta local, solo para probar)"]
        idx = p.choose("¿Qué hago?", options, 0)
        label = options[idx]
        if label.startswith("Instalarlo"):
            if not drive.brew_install():
                p.fail("brew no pudo instalarlo; usa la página de descarga")
                continue
        elif label.startswith("Abrir"):
            drive.open_download()
        else:
            break
        p.say("Abre Google Drive, inicia sesión con tu cuenta y espera a que aparezca 'Google Drive' en Finder.")
        p.wait("Enter cuando esté listo")
        roots = drive.roots()
    if not roots:
        return config.home() / config.SHARE_DIRNAME
    pick = 0
    if len(roots) > 1:
        pick = p.choose("Varias cuentas. ¿Cuál uso?", [drive.account_label(r) for r in roots], 0)
    root = roots[pick] / config.SHARE_DIRNAME
    p.ok(f"Drive: {drive.account_label(roots[pick])} → {root}")
    return root


def step_projects(p: Prompter, cfg: config.Config, a) -> None:
    p.step(3, TOTAL, "Qué proyectos pueden verse")
    counts = _count_projects(cfg.vault)
    counts.pop(UNSCOPED, None)
    names = sorted(counts, key=lambda n: (-counts[n], n))
    p.say("Nada se comparte por defecto. Solo los NOMBRES de proyecto se publican como catálogo,")
    p.say("y el contenido de uno solo sale cuando tú se lo pides a ChatGPT/Claude.")
    p.say("Marca los proyectos privados o de clientes para que ni su nombre aparezca:")
    shown = names[:30]
    for i, n in enumerate(shown, 1):
        print(f"    {i:>2}) {n}  ({counts[n]})")
    if len(names) > len(shown):
        p.dim(f"... y {len(names) - len(shown)} más (puedes ocultar otros después: memo-bridge projects hide <nombre>)")
    hide: List[str] = []
    if a.hide:
        hide = [h.strip() for h in a.hide.split(",") if h.strip()]
    elif p.interactive:
        hide = [shown[i] for i in p.multi("¿Cuáles oculto?", len(shown))]
    known = set(names)
    for n in hide:
        if n in known:
            proj.set_state(cfg, n, proj.HIDDEN)
    if hide:
        p.ok("ocultos: " + ", ".join(h for h in hide if h in known))
    if p.interactive or a.hide or a.confirm_catalog:
        cfg.state_dir.mkdir(parents=True, exist_ok=True)
        cfg.catalog_confirmed.write_text("1")
        p.ok("catálogo de nombres publicado")
    else:
        p.warn("catálogo NO publicado (modo no interactivo). Publícalo con: memo-bridge projects confirm")


def step_core(p: Prompter, cfg: config.Config, a) -> None:
    p.step(4, TOTAL, "Resumen sobre ti (CORE.md)")
    cands = [m for m in iter_memories(cfg.vault) if m.type in ("preference", "feedback")
             and redact(m.title + m.body)[1] == 0]
    cands.sort(key=lambda m: m.updated, reverse=True)
    cands.sort(key=lambda m: m.project != "_global")  # stable: _global first, newest first inside
    cands = cands[:15]
    if not cands or not p.interactive:
        p.dim("saltado (puedes elegir después: memo-bridge core add <id>)")
        return
    p.say("Esto lo lee SIEMPRE el agente. Elige solo lo que quieras que sepa de ti en cualquier chat:")
    for i, m in enumerate(cands, 1):
        print(f"    {i:>2}) {m.title[:70]}  [{m.project}]")
    picked = p.multi("¿Cuáles incluyo?", len(cands))
    core.save(cfg, core.load(cfg) + [cands[i].id for i in picked])
    p.ok(f"{len(picked)} incluidas en CORE.md" if picked else "ninguna por ahora")


def step_export(p: Prompter, cfg: config.Config) -> None:
    ingest.ensure_dirs(cfg)
    res = export.run_export(cfg)
    p.ok(f"carpeta lista en {cfg.share_root} ({res['changed']} archivos)")


def step_launchd(p: Prompter, cfg: config.Config, memo_bin: str, a) -> None:
    p.step(5, TOTAL, "Automático")
    if a.no_launchd:
        p.dim("saltado (--no-launchd)")
        return
    times = " y ".join(f"{h:02d}:{m:02d}" for h, m in launchd.DAILY_TIMES)
    p.say("Un LaunchAgent es una tarea de macOS que corre sola, sin abrir ninguna app. Esto es lo que hará:")
    p.say(f"  • cuándo: al iniciar sesión en tu Mac (al encenderla o entrar a tu usuario) y a las {times}; si estaba dormida, al despertar.")
    p.say("  • qué hace: 1) publica en Drive tus proyectos compartidos (CORE.md, PROJECTS.md, out/).")
    p.say("              2) recoge lo que ChatGPT/Claude dejaron en inbox/ y lo guarda en cuarentena")
    p.say("                 (etiquetas staging + _uncertain), nunca directo a tus memorias.")
    p.say("              3) aplica pedidos de compartir/dejar de compartir (salvo proyectos hidden).")
    p.say("  • qué NO hace: no borra ni modifica tus memorias existentes, no corre en segundo plano")
    p.say("    todo el día (solo unos segundos por vez) y no envía nada fuera de tu carpeta de Drive.")
    p.say(f"  • dónde vive: ~/Library/LaunchAgents/{launchd.LABEL}.plist. Para quitarlo: memo-bridge uninstall.")
    p.say("  • sin él, la sincronización solo ocurre cuando ejecutas: memo-bridge run")
    if p.confirm("¿Lo activo?", True):
        target = launchd.install(cfg.state_dir, os.path.dirname(memo_bin))
        p.ok(f"activo ({target})")
    else:
        p.dim("ok, ejecútalo a mano con: memo-bridge run")
    if claude_hook.status() == "absent":
        p.say("")
        p.say("Además, un hook de Claude Code: cada vez que abras una sesión lanza una sincronización en")
        p.say("segundo plano (tarda ~0,05 s, no te retrasa) si pasaron más de 3 horas desde la última.")
        p.say("Edita ~/.claude/settings.json: solo agrega una entrada SessionStart y guarda una copia (.memo-bridge.bak).")
        p.say("Quitarlo: memo-bridge hooks uninstall.")
        if p.confirm("¿Lo agrego?", True):
            p.ok("hook de Claude Code instalado" if claude_hook.install() in ("installed", "already") else "no pude instalarlo")
        else:
            p.dim("ok; puedes hacerlo luego con: memo-bridge hooks install")
    elif claude_hook.status() == "installed":
        p.ok("hook de Claude Code ya instalado")


def step_connect(p: Prompter) -> None:
    p.step(6, TOTAL, "Conectar ChatGPT y Claude")
    text = export.AGENT_INSTRUCTIONS
    p.say("El chat no puede conectarse a Drive por sí solo: el conector lo activas tú, una vez, en cada app")
    p.say("(en ChatGPT y Claude, desde los ajustes o conectores de la web; el celular usa lo que activaste ahí).")
    p.say("En un Project de ChatGPT y en uno de Claude: activa el conector de Google Drive y pega esto en las instrucciones:")
    print()
    for line in text.strip().splitlines():
        print("    " + line)
    print()
    if shutil.which("pbcopy") and p.interactive and p.confirm("¿Lo copio al portapapeles?", True):
        subprocess.run(["pbcopy"], input=text, text=True)
        p.ok("copiado")
    if p.interactive and p.confirm("¿Abro claude.ai/projects y chatgpt.com?", False):
        import webbrowser
        webbrowser.open("https://claude.ai/projects")
        webbrowser.open("https://chatgpt.com/")


def step_smoke(p: Prompter, cfg: config.Config, a) -> bool:
    p.step(7, TOTAL, "Prueba rápida")
    if a.no_smoke or not p.confirm("Creo una nota de prueba en cuarentena y la borro enseguida (solo esa). ¿Sigo?", True):
        p.dim("saltado")
        return True
    note = cfg.inbox / TEST_NOTE
    note.write_text("Prueba de memo-bridge\nNota de prueba creada por el asistente de instalación.\n", encoding="utf-8")
    res = ingest.process_notes(cfg)
    if not res["saved"]:
        p.fail("la nota no entró a cuarentena (¿memo respondió?). Corre: memo-bridge doctor")
        note.unlink(missing_ok=True)
        return False
    mid = res["saved"][0]
    p.ok(f"entró a cuarentena ({mid[:8]})")
    if inbox.reject(cfg, mid):
        p.ok("y se borró (solo esa nota de prueba; tus memorias no se tocaron)")
    else:
        p.warn(f"no pude borrarla sola: memo-bridge inbox reject {mid[:8]}")
    return True


def run(a) -> int:
    p = Prompter(yes=a.yes)
    print()
    print(p._c("\033[1m", "memo-bridge · asistente de instalación"))
    got = step_memo(p, a)
    if got is None:
        return 1
    memo_bin, vault = got
    share_root = step_drive(p, a)
    config.save_config(str(vault), str(share_root), memo_bin)
    cfg = config.load()
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    ingest.ensure_dirs(cfg)
    step_projects(p, cfg, a)
    step_core(p, cfg, a)
    step_export(p, cfg)
    step_launchd(p, cfg, memo_bin, a)
    step_connect(p)
    ok = step_smoke(p, cfg, a)
    print()
    p.ok("Listo." if ok else "Terminé con avisos: revisa `memo-bridge doctor`.")
    p.say("Comandos útiles: memo-bridge status · doctor · inbox · projects list · pause")
    return 0 if ok else 1
