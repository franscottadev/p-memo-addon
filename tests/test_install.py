import hashlib
import json
import os
import plistlib
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from memo_bridge import claude_hook, cli, config, doctor, drive, export, ingest, inbox, launchd, projects as proj, wizard
from memo_bridge.prompt import Prompter
from tests.test_bridge import Base, write_mem


def snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


class VaultSafety(Base):
    def test_vault_untouched_by_export_ingest_requests(self):
        before = snapshot(self.vault)
        proj.set_state(self.cfg, "alpha", proj.SHARED)
        (self.cfg.requests / "share-secretco.md").write_text("x")
        (self.cfg.inbox / "chatgpt-a.md").write_text("T\nbody")
        calls = []
        ingest.process_requests(self.cfg)
        ingest.process_notes(self.cfg, lambda a, s: (calls.append(a) or (0, json.dumps({"id": "z" * 32}))))
        export.run_export(self.cfg)
        self.assertEqual(snapshot(self.vault), before)
        # the only memo write is a quarantined save
        self.assertEqual(len(calls), 1)
        self.assertIn("staging", calls[0])

    def test_guard_refuses_non_bridge_memories(self):
        write_mem(self.vault, "alpha", "1" * 32, "Mine", "b", tags=["staging"])            # staging but no src:
        write_mem(self.vault, "alpha", "2" * 32, "Plain", "b", tags=["_uncertain"])        # not ours
        write_mem(self.vault, "alpha", "3" * 32, "Ours", "b", tags=["staging", "src:claude"])
        calls = []
        run = lambda a, s: (calls.append(a) or (0, ""))
        self.assertFalse(inbox.reject(self.cfg, "1" * 32, run))
        self.assertFalse(inbox.reject(self.cfg, "2" * 32, run))
        self.assertFalse(inbox.reject(self.cfg, "a" * 32, run))          # regular memory from setUp
        self.assertFalse(inbox.accept(self.cfg, "1" * 32, "alpha", run))
        self.assertFalse(inbox.reject(self.cfg, "333", run))             # prefix too short
        self.assertEqual(calls, [])
        self.assertTrue(inbox.reject(self.cfg, "3" * 32, run))
        self.assertEqual(len(calls), 1)

    def test_bridge_never_uses_destructive_memo_commands(self):
        src = "".join(p.read_text() for p in Path("memo_bridge").glob("*.py"))
        for cmd in ("migrate", "reindex", "maintain", "dedupe", "restore", "consolidate", "\"init\""):
            self.assertNotIn(f'memo_bin, {cmd}', src)
            self.assertNotIn(f'"memo", {cmd}', src)


class Launchd(unittest.TestCase):
    def test_plist_has_no_personal_paths(self):
        with tempfile.TemporaryDirectory() as t:
            ran = []
            target = launchd.install(Path(t) / "logs", "/opt/x/bin", python="/py/bin/python", runner=lambda a: (ran.append(a) or 0),
                                     target=Path(t) / "agent.plist")
            data = plistlib.loads(target.read_bytes())
            self.assertEqual(data["ProgramArguments"], ["/py/bin/python", "-m", "memo_bridge.cli", "run"])
            self.assertTrue(data["EnvironmentVariables"]["PATH"].startswith("/opt/x/bin"))
            self.assertEqual(data["StartCalendarInterval"], [{"Hour": 9, "Minute": 0}, {"Hour": 18, "Minute": 0}])
            self.assertTrue(data["RunAtLoad"])
            self.assertNotIn("StartInterval", data)
            self.assertTrue(any("bootstrap" in a for a in ran))
            self.assertTrue(launchd.uninstall(runner=lambda a: 0, target=target))
            self.assertFalse(target.exists())


class DriveDetect(unittest.TestCase):
    def test_roots_and_accounts(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "Library/CloudStorage/GoogleDrive-a@x.com/My Drive").mkdir(parents=True)
            (Path(t) / "Library/CloudStorage/GoogleDrive-b@x.com/Mi unidad").mkdir(parents=True)
            with mock.patch.dict(os.environ, {"HOME": t}):
                r = drive.roots()
                self.assertEqual([drive.account_label(x) for x in r], ["a@x.com", "b@x.com"])
                self.assertEqual(config.detect_drive_root(), r[0] / config.SHARE_DIRNAME)

    def test_none_found(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"HOME": t}):
            self.assertEqual(drive.roots(), [])


class PrompterTests(unittest.TestCase):
    def test_non_interactive_returns_defaults(self):
        p = Prompter(yes=True)
        self.assertFalse(p.interactive)
        self.assertEqual(p.ask("q", "d"), "d")
        self.assertTrue(p.confirm("q", True))
        self.assertEqual(p.choose("q", ["a", "b"], 1), 1)
        self.assertEqual(p.multi("q", 5), [])

    def test_multi_parsing(self):
        p = Prompter(yes=True)
        p._tty = object()
        p.yes = False
        p._read = lambda prompt: "1, 3, 5-7, 99, x"
        self.assertEqual(p.multi("q", 8), [0, 2, 4, 5, 6])


class WizardNonInteractive(Base):
    def test_yes_mode_end_to_end_without_touching_system(self):
        a = Namespace(yes=True, vault=str(self.vault), share_root=str(self.share), hide="secretco",
                      confirm_catalog=False, no_launchd=True, no_smoke=True)
        before = snapshot(self.vault)
        with mock.patch.object(wizard, "_find_memo", return_value="/bin/echo"), \
             mock.patch.object(doctor, "memo_version", return_value=(4, 16, 0)):
            rc = wizard.run(a)
        self.assertEqual(rc, 0)
        cfg = config.load()
        self.assertEqual(proj.state_of(proj.load(cfg), "secretco"), proj.HIDDEN)
        self.assertTrue(cfg.catalog_confirmed.exists())          # --hide implies a decision was made
        self.assertTrue((self.share / "CORE.md").exists())
        self.assertNotIn("secretco", (self.share / "PROJECTS.md").read_text())
        self.assertEqual(list(self.cfg.out.glob("*.md")), [])    # nothing shared
        self.assertEqual(snapshot(self.vault), before)

    def test_yes_mode_does_not_publish_catalog_without_decision(self):
        a = Namespace(yes=True, vault=str(self.vault), share_root=str(self.share), hide=None,
                      confirm_catalog=False, no_launchd=True, no_smoke=True)
        with mock.patch.object(wizard, "_find_memo", return_value="/bin/echo"), \
             mock.patch.object(doctor, "memo_version", return_value=(4, 16, 0)):
            wizard.run(a)
        self.assertFalse(config.load().catalog_confirmed.exists())

    def test_missing_memo_fails_with_install_hint(self):
        a = Namespace(yes=True, vault=None, share_root=None, hide=None, confirm_catalog=False, no_launchd=True, no_smoke=True)
        with mock.patch.object(wizard, "_find_memo", return_value=None):
            self.assertEqual(wizard.run(a), 1)


class DoctorTests(Base):
    def test_render_shows_fix_for_failures(self):
        checks = doctor.run_checks(None)
        out = doctor.render(checks)
        self.assertIn("memo-bridge setup", out)


class ClaudeHook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"
        self.original = {"model": "x", "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "sh other.sh"}]}],
                                                  "PreCompact": [{"hooks": [{"type": "command", "command": "keep"}]}]}}
        self.path.write_text(json.dumps(self.original))

    def tearDown(self):
        self.tmp.cleanup()

    def test_install_is_surgical_and_idempotent(self):
        self.assertEqual(claude_hook.status(self.path), "absent")
        self.assertEqual(claude_hook.install(self.path, command='"/x/memo-bridge" tick --background'), "installed")
        data = json.loads(self.path.read_text())
        self.assertEqual(data["model"], "x")
        self.assertEqual(data["hooks"]["PreCompact"], self.original["hooks"]["PreCompact"])
        self.assertEqual(data["hooks"]["SessionStart"][0], self.original["hooks"]["SessionStart"][0])
        self.assertEqual(len(data["hooks"]["SessionStart"]), 2)
        self.assertEqual(claude_hook.install(self.path, command='"/x/memo-bridge" tick --background'), "already")
        self.assertEqual(len(json.loads(self.path.read_text())["hooks"]["SessionStart"]), 2)
        self.assertEqual(json.loads(self.path.with_name("settings.json.memo-bridge.bak").read_text()), self.original)

    def test_uninstall_restores_original_content(self):
        claude_hook.install(self.path, command='"/x/memo-bridge" tick --background')
        self.assertEqual(claude_hook.uninstall(self.path), "removed")
        self.assertEqual(json.loads(self.path.read_text()), self.original)
        self.assertEqual(claude_hook.uninstall(self.path), "absent")

    def test_refuses_unreadable_and_missing(self):
        self.path.write_text("{not json")
        self.assertEqual(claude_hook.install(self.path), "unreadable")
        self.assertEqual(self.path.read_text(), "{not json")
        self.assertEqual(claude_hook.install(Path(self.tmp.name) / "nope.json"), "no-claude-code")


class Tick(Base):
    def _configure(self):
        config.save_config(str(self.vault), str(self.share), "memo")

    def test_tick_debounces_and_respects_pause(self):
        self._configure()
        runs = []
        with mock.patch.object(cli, "cmd_run", lambda a: runs.append(1) or 0):
            ns = Namespace(max_age=180, background=False)
            cli.cmd_tick(ns); cli.cmd_tick(ns)
            self.assertEqual(len(runs), 1)                 # second call is inside the window
            (self.cfg.state_dir / "last_tick").write_text("0")
            cli.cmd_tick(ns)
            self.assertEqual(len(runs), 2)
            (self.cfg.state_dir / "last_tick").write_text("0")
            self.cfg.paused_flag.write_text("1")
            cli.cmd_tick(ns)
            self.assertEqual(len(runs), 2)                 # paused

    def test_tick_background_spawns_detached_and_returns(self):
        self._configure()
        with mock.patch.object(cli.subprocess, "Popen") as popen:
            self.assertEqual(cli.cmd_tick(Namespace(max_age=1, background=True)), 0)
        kwargs = popen.call_args.kwargs
        self.assertTrue(kwargs["start_new_session"])
        self.assertIn("memo_bridge.cli", popen.call_args.args[0])

    def test_tick_without_config_is_silent_noop(self):
        self.assertEqual(cli.cmd_tick(Namespace(max_age=1, background=True)), 0)


if __name__ == "__main__":
    unittest.main()


class UninstallSafety(unittest.TestCase):
    def test_refuses_vault_parents_children_home(self):
        import tempfile
        from pathlib import Path
        from memo_bridge import cli
        with tempfile.TemporaryDirectory() as d:
            vault = Path(d) / "a" / "memo"
            (vault / "proj").mkdir(parents=True)
            self.assertFalse(cli._safe_to_delete(vault, vault))
            self.assertFalse(cli._safe_to_delete(vault.parent, vault))
            self.assertFalse(cli._safe_to_delete(vault / "proj", vault))
            self.assertFalse(cli._safe_to_delete(Path.home(), None))
            self.assertFalse(cli._safe_to_delete(Path("/"), None))
            other = Path(d) / "b" / ".memo-bridge"
            other.mkdir(parents=True)
            self.assertTrue(cli._safe_to_delete(other, vault))


class HelpTests(unittest.TestCase):
    def test_every_command_described_and_sync_alias(self):
        import io, contextlib
        from memo_bridge import cli
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as r:
            cli.main(["--help"])
        self.assertEqual(r.exception.code, 0)
        out = buf.getvalue()
        for cmd in ("setup", "status", "doctor", "sync", "run", "projects", "inbox", "core", "pause",
                    "instructions", "export", "ingest", "hooks", "tick", "update", "uninstall"):
            self.assertIn(cmd, out)
        parser_help = [l for l in out.splitlines() if l.strip().startswith(("sync ", "inbox "))]
        self.assertTrue(all(len(l.split()) > 2 for l in parser_help))

    def test_agent_text_mentions_sync(self):
        from memo_bridge import export
        self.assertIn("memo-bridge sync", export.AGENT_INSTRUCTIONS)
        self.assertIn("memo-bridge sync", export.PROTOCOL)
