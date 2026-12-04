import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from memo_bridge import core, export, ingest, inbox, projects as proj
from memo_bridge.config import Config
from memo_bridge.redact import redact


def write_mem(root: Path, project: str, mid: str, title: str, body: str, mtype="note", tags=None):
    tags = list(tags or []) + [f"project:{project}"]
    d = root / project
    d.mkdir(parents=True, exist_ok=True)
    fm = "---\nid: %s\ntitle: %s\ntype: %s\nupdated: '2026-12-01T10:00:00'\ntags:\n%s\n---\n\n%s\n" % (
        mid, title, mtype, "\n".join(f"- {t}" for t in tags), body)
    (d / f"{mid}.md").write_text(fm, encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        os.environ["MEMO_BRIDGE_HOME"] = str(t / "home")
        self.vault, self.share = t / "vault", t / "share"
        self.vault.mkdir()
        self.cfg = Config(vault=self.vault, share_root=self.share, memo_bin="memo")
        ingest.ensure_dirs(self.cfg)
        self.cfg.state_dir.mkdir(parents=True, exist_ok=True)
        write_mem(self.vault, "_global", "g" * 32, "Prefers caveman", "Always answer short.", "preference")
        write_mem(self.vault, "alpha", "a" * 32, "Alpha fact", "alpha body", "fact")
        write_mem(self.vault, "secretco", "b" * 32, "Client stuff", "client body", "fact")
        write_mem(self.vault, "alpha", "c" * 32, "Key", "token = abcdef1234567890SECRET", "fact")
        write_mem(self.vault, "alpha", "d" * 32, "Vault secret", "x", "secret")

    def tearDown(self):
        self.tmp.cleanup()


class ExportTests(Base):
    def test_default_nothing_shared(self):
        self.cfg.catalog_confirmed.write_text("1")
        export.run_export(self.cfg)
        self.assertTrue((self.share / "CORE.md").exists())
        self.assertEqual(list(self.cfg.out.glob("*.md")), [])
        cat = (self.share / "PROJECTS.md").read_text()
        self.assertIn("alpha", cat)
        self.assertNotIn("alpha body", cat)

    def test_core_is_opt_in_by_selection(self):
        export.run_export(self.cfg)
        text = (self.share / "CORE.md").read_text()
        self.assertIn("inbox/requests/share-", text)
        self.assertNotIn("Prefers caveman", text)  # untagged _global memory must NOT leak
        write_mem(self.vault, "_global", "h" * 32, "Curated pref", "Short answers", "preference")
        core.add(self.cfg, "h" * 32)
        export.run_export(self.cfg)
        self.assertIn("Curated pref", (self.share / "CORE.md").read_text())

    def test_catalog_hidden_until_confirmed(self):
        export.run_export(self.cfg)
        self.assertNotIn("alpha", (self.share / "PROJECTS.md").read_text())
        self.cfg.catalog_confirmed.write_text("1")
        export.run_export(self.cfg)
        self.assertIn("alpha", (self.share / "PROJECTS.md").read_text())

    def test_shared_exports_redacted_and_skips_secret_type(self):
        proj.set_state(self.cfg, "alpha", proj.SHARED)
        export.run_export(self.cfg)
        out = (self.cfg.out / "alpha.md").read_text()
        self.assertIn("alpha body", out)
        self.assertNotIn("abcdef1234567890SECRET", out)
        self.assertIn("[REDACTED]", out)
        self.assertNotIn("Vault secret", out)

    def test_hidden_not_in_catalog_nor_exported(self):
        self.cfg.catalog_confirmed.write_text("1")
        proj.set_state(self.cfg, "secretco", proj.HIDDEN)
        export.run_export(self.cfg)
        self.assertNotIn("secretco", (self.share / "PROJECTS.md").read_text())
        self.assertFalse((self.cfg.out / "secretco.md").exists())

    def test_unshare_removes_file(self):
        proj.set_state(self.cfg, "alpha", proj.SHARED)
        export.run_export(self.cfg)
        proj.set_state(self.cfg, "alpha", proj.NOT_SHARED)
        export.run_export(self.cfg)
        self.assertFalse((self.cfg.out / "alpha.md").exists())

    def test_idempotent(self):
        proj.set_state(self.cfg, "alpha", proj.SHARED)
        export.run_export(self.cfg)
        self.assertEqual(export.run_export(self.cfg)["changed"], 0)

    def test_staging_never_exported(self):
        write_mem(self.vault, "alpha", "e" * 32, "Remote note", "injected", tags=["staging", "_uncertain"])
        proj.set_state(self.cfg, "alpha", proj.SHARED)
        export.run_export(self.cfg)
        self.assertNotIn("injected", (self.cfg.out / "alpha.md").read_text())


class RequestTests(Base):
    def _req(self, name):
        (self.cfg.requests / name).write_text("please")

    def test_share_and_unshare(self):
        self._req("share-alpha.md")
        r = ingest.process_requests(self.cfg)
        self.assertEqual(r["shared"], ["alpha"])
        self.assertEqual(proj.state_of(proj.load(self.cfg), "alpha"), proj.SHARED)
        self._req("unshare-alpha.md")
        ingest.process_requests(self.cfg)
        self.assertEqual(proj.state_of(proj.load(self.cfg), "alpha"), proj.NOT_SHARED)

    def test_hidden_and_unknown_rejected(self):
        proj.set_state(self.cfg, "secretco", proj.HIDDEN)
        self._req("share-secretco.md")
        self._req("share-nope.md")
        self._req("weird.md")
        r = ingest.process_requests(self.cfg)
        self.assertEqual(r["shared"], [])
        self.assertEqual(len(r["rejected"]), 3)
        self.assertEqual(proj.state_of(proj.load(self.cfg), "secretco"), proj.HIDDEN)

    def test_ttl_expires(self):
        proj.set_state(self.cfg, "alpha", proj.SHARED)
        self.assertEqual(proj.expire(self.cfg, now=time.time() + 8 * 86400), ["alpha"])
        self.assertEqual(proj.state_of(proj.load(self.cfg), "alpha"), proj.NOT_SHARED)


class NoteTests(Base):
    def setUp(self):
        super().setUp()
        self.calls = []

        def runner(args, stdin):
            self.calls.append((args, stdin))
            return 0, json.dumps({"id": "f" * 32})

        self.runner = runner

    def test_note_quarantined_and_redacted(self):
        (self.cfg.inbox / "chatgpt-idea.md").write_text("# My idea\napi_key = sk-abcdefghijklmnopqrstuvwx\nbody")
        r = ingest.process_notes(self.cfg, self.runner)
        self.assertEqual(r["saved"], ["f" * 32])
        args, stdin = self.calls[0]
        self.assertIn("staging", args)
        self.assertIn("_uncertain", args)
        self.assertIn("src:chatgpt", args)
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwx", stdin)
        self.assertFalse((self.cfg.inbox / "chatgpt-idea.md").exists())

    def test_binary_and_huge_rejected(self):
        (self.cfg.inbox / "claude-bin.md").write_bytes(b"abc\x00def")
        (self.cfg.inbox / "claude-big.md").write_text("x" * 30000)
        r = ingest.process_notes(self.cfg, self.runner)
        self.assertEqual(r["saved"], [])
        self.assertEqual(len(r["rejected"]), 2)
        self.assertEqual(self.calls, [])

    def test_failed_save_leaves_file_for_retry(self):
        (self.cfg.inbox / "claude-a.md").write_text("title\nbody")
        ingest.process_notes(self.cfg, lambda a, s: (1, ""))
        self.assertTrue((self.cfg.inbox / "claude-a.md").exists())

    def test_inbox_accept_reject(self):
        write_mem(self.vault, "unsorted", "9" * 32, "Remote", "b", tags=["staging", "_uncertain", "src:claude"])
        got = []
        self.assertTrue(inbox.accept(self.cfg, "99999999", "alpha", lambda a, s: (got.append(a) or (0, ""))))
        self.assertIn("project:alpha", got[0])
        self.assertNotIn("staging", got[0])
        self.assertTrue(inbox.reject(self.cfg, "99999999", lambda a, s: (got.append(a) or (0, ""))))
        self.assertIn("--yes", got[1])


class RedactTests(unittest.TestCase):
    def test_patterns(self):
        for s in ["ghp_" + "a" * 30, "AKIA" + "A" * 16, "password: hunter2hunter2", "https://u:pw@host/x",
                  "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----"]:
            out, n = redact(s)
            self.assertGreater(n, 0, s)
        self.assertEqual(redact("plain text")[1], 0)


if __name__ == "__main__":
    unittest.main()
