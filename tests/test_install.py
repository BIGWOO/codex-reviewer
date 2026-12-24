"""Exercise the release installer against disposable local remotes, without a model."""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import install
from tests.helpers import git, init_git_fixture, make_fake_codex, read_fake_log


class InstallerTests(unittest.TestCase):
    def setUp(self):
        output = redirect_stdout(io.StringIO())
        self.messages = output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "同事 Home"
        self.home.mkdir()
        self.target = self.home / ".agents" / "skills" / install.NAME
        self.legacy = self.home / ".codex" / "skills" / install.NAME
        self.remote = init_git_fixture(self.home / "source")
        # Windows TEMP may sit below a real user installation. Stop the project
        # override search at the fixture's Git root, including in subprocesses.
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.remote)
        self.patch_value(install, "REPO", self.remote.as_uri())
        env = patch.dict(os.environ, {"CODEX_HOME": str(self.home / ".codex"),
                                      "CODEX_REVIEWER_SKILL_DIR": "", "CODEX_REVIEWER_CODEX_BIN": ""})
        env.start()
        self.addCleanup(env.stop)
        (self.remote / "scripts").mkdir()
        (self.remote / "scripts/codex_review.py").write_text("v2\n")
        (self.remote / "SKILL.md").write_text("name: codex-reviewer\n")
        self.commit(self.remote, "v2")
        git(self.remote, "tag", "v261001")
        # Match the manual copy byte for byte even on Windows with core.autocrlf=false.
        (self.remote / "scripts/codex_review.py").write_bytes(b"v3\n")
        self.commit(self.remote, "v3")
        git(self.remote, "tag", "v3.0.0")
        (self.remote / "scripts/codex_review.py").write_text("v3 patch\n")
        self.commit(self.remote, "patch")
        git(self.remote, "tag", install.VERSION)
        self.release = git(self.remote, "rev-parse", "HEAD").stdout.strip()
        (self.remote / "unreleased").write_text("main only")
        self.commit(self.remote, "unreleased")

    def patch_value(self, obj, name, value):
        change = patch.object(obj, name, value)
        change.start()
        self.addCleanup(change.stop)

    def commit(self, repo, message):
        git(repo, "add", ".")
        git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-qm", message)

    def old(self, target):
        git(self.home, "clone", "--quiet", "--branch", "v261001", install.REPO, str(target))
        git(target, "switch", "-c", "main")

    def copy(self):
        (self.target / "scripts").mkdir(parents=True)
        (self.target / "scripts/codex_review.py").write_bytes(b"v2\r\n")
        shutil.copyfile(self.remote / "SKILL.md", self.target / "SKILL.md")

    def test_clean_install_and_rerun_use_release_even_if_main_is_newer(self):
        install.install(self.target, dry_run=True)
        self.assertIn(str(self.target), self.messages.getvalue())
        self.assertFalse(self.target.parent.exists())
        for _ in range(2):
            install.install(self.target)
            self.assertEqual(install.check_checkout(self.target), self.release)
            self.assertFalse((self.target / "unreleased").exists())

    def test_standalone_dry_run_reports_utf8_path_without_writes(self):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", str(Path(install.__file__).resolve()),
             "--migrate", "--ensure-cli", "--dry-run"],
            cwd=self.remote, capture_output=True, encoding="utf-8",
            env={**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"目標 {self.target}", result.stdout)
        self.assertFalse(self.target.parent.exists())

    def test_upgrade_legacy_checkout_in_place(self):
        self.old(self.legacy)
        target = install.locate(self.home)
        self.assertEqual(target, self.legacy)
        install.install(target)
        self.assertEqual(install.check_checkout(target), self.release)
        self.assertFalse(self.target.exists())

    def test_dirty_fork_and_diverged_checkout_remain_intact(self):
        self.old(self.target)
        edit = self.target / "notes"
        edit.write_text("mine")
        with self.assertRaisesRegex(install.Stop, "本機修改"):
            install.install(self.target)
        self.commit(self.target, "own")
        before = install.check_checkout(self.target)
        with self.assertRaisesRegex(install.Stop, "額外提交"):
            install.install(self.target)
        self.assertEqual(install.check_checkout(self.target), before)
        git(self.target, "remote", "set-url", "origin", "https://example.invalid/fork")
        with self.assertRaisesRegex(install.Stop, "origin"):
            install.install(self.target)
        self.assertEqual(edit.read_text(), "mine")

    def test_legacy_alias_is_not_a_second_copy(self):
        self.target.mkdir(parents=True)
        self.legacy.parent.mkdir(parents=True)
        if os.name == "nt":
            subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(self.legacy),
                            str(self.target)], check=True, capture_output=True)
        else:
            self.legacy.symlink_to(self.target, target_is_directory=True)
        self.assertEqual(install.locate(self.home), self.target)

    def test_duplicate_roots_and_missing_override_are_actionable(self):
        self.target.mkdir(parents=True)
        self.legacy.mkdir(parents=True)
        with self.assertRaisesRegex(install.Stop, "多份安裝"):
            install.locate(self.home)
        self.legacy.rmdir()
        with patch.dict(os.environ, {"CODEX_REVIEWER_SKILL_DIR": str(self.home / "absent")}):
            with self.assertRaisesRegex(install.Stop, "不存在"):
                install.locate(self.home)

    def test_copy_migration_keeps_backup_and_requires_opt_in(self):
        self.copy()
        with self.assertRaisesRegex(install.Stop, "migrate"):
            install.install(self.target)
        install.install(self.target, migrate=True)
        self.assertEqual(install.check_checkout(self.target), self.release)
        backups = list(self.target.parent.parent.glob("codex-reviewer-backup-*/codex-reviewer"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "scripts/codex_review.py").read_bytes(), b"v2\r\n")

    def test_previous_v3_copy_is_backed_up_before_patch_upgrade(self):
        self.copy()
        entry = Path("scripts/codex_review.py")
        (self.target / entry).write_bytes(b"v3\n")
        install.install(self.target, migrate=True)
        self.assertEqual((self.target / entry).read_text(), "v3 patch\n")
        backup, = self.target.parent.parent.glob("codex-reviewer-backup-*/codex-reviewer")
        self.assertEqual((backup / entry).read_bytes(), b"v3\n")

    def test_copy_with_local_edits_is_not_replaced(self):
        self.copy()
        marker = self.target / "SKILL.md"
        marker.write_text("local customization")
        with self.assertRaisesRegex(install.Stop, "客製"):
            install.install(self.target, migrate=True)
        self.assertEqual(marker.read_text(), "local customization")

    def test_failed_replacement_restores_original(self):
        self.copy()
        rename = Path.rename

        def fail_staged(path, destination):
            if path.parent.name.startswith(".reviewer-"):
                raise PermissionError("locked")
            return rename(path, destination)

        with patch.object(Path, "rename", fail_staged), self.assertRaises(PermissionError):
            install.install(self.target, migrate=True)
        self.assertEqual((self.target / "scripts/codex_review.py").read_bytes(), b"v2\r\n")

    def test_invalid_pin_never_bootstraps(self):
        with patch.dict(os.environ, {"CODEX_REVIEWER_CODEX_BIN": str(self.home / "missing")}), \
                patch.object(install, "bootstrap_cli") as bootstrap:
            with self.assertRaisesRegex(install.Stop, "CODEX_REVIEWER_CODEX_BIN"):
                install.ensure_cli(Path(__file__).resolve().parents[1])
            bootstrap.assert_not_called()

    def test_npm_only_bootstraps_without_starting_node_and_respects_pins(self):
        shim = self.home / "codex"
        shim.write_bytes(b"node node_modules/@openai/codex/bin/codex.js")
        shim.chmod(0o755)
        project = Path(__file__).resolve().parents[1]
        with patch.dict(os.environ, {"PATH": str(self.home), "LOCALAPPDATA": str(self.home),
                                     "CODEX_INSTALL_DIR": str(self.home)}), \
                patch("install.Path.home", return_value=self.home), \
                patch.object(install, "bootstrap_cli") as bootstrap, \
                patch("subprocess.run") as run:
            with self.assertRaisesRegex(install.Stop, "安裝後仍找不到"):
                install.ensure_cli(project)
            bootstrap.assert_called_once()
            with patch.dict(os.environ, {"CODEX_REVIEWER_CODEX_BIN": str(shim)}):
                with self.assertRaisesRegex(install.Stop, "CODEX_REVIEWER_CODEX_BIN"):
                    install.ensure_cli(project)
            bootstrap.assert_called_once()
            run.assert_not_called()

    def test_official_installer_uses_separate_directory_on_conflict(self):
        visible = self.home / "bin"
        visible.mkdir()
        (visible / "codex").write_bytes(b"old launcher")
        with patch.dict(os.environ, {"CODEX_INSTALL_DIR": str(visible)}), \
                patch("urllib.request.urlopen", return_value=io.BytesIO(b"stub")) as download, \
                patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run:
            install.bootstrap_cli()
        extension = "ps1" if os.name == "nt" else "sh"
        self.assertEqual(download.call_args.args[0], "https://chatgpt.com/codex/install." + extension)
        env = run.call_args.kwargs["env"]
        self.assertEqual(Path(env["CODEX_INSTALL_DIR"]), self.home / ".codex/packages/reviewer-bin")
        self.assertEqual(env["CODEX_NON_INTERACTIVE"], "1")
        self.assertNotIn("-ExecutionPolicy", run.call_args.args[0])

    @unittest.skipIf(os.name == "nt", "POSIX executable fixture")
    def test_validate_never_runs_inference_or_exposes_login_output(self):
        fake = make_fake_codex(self.home / "packages" / "standalone")
        log = self.home / "calls"
        project = Path(__file__).resolve().parents[1]
        stream = io.StringIO()
        with patch.dict(os.environ, {"CODEX_REVIEWER_CODEX_BIN": str(fake),
                                     "FAKE_CODEX_LOG": str(log), "FAKE_CODEX_LOGIN_OUTPUT": "secret-value",
                                     "CODEX_REVIEWER_AUTO_UPDATE": "1"}), redirect_stdout(stream):
            install.validate(project, True)
            with patch.dict(os.environ, {"FAKE_CODEX_LOGIN_EXIT": "1"}):
                with self.assertRaisesRegex(install.Stop, "auth_config"):
                    install.validate(project, True)
        self.assertNotIn("secret-value", stream.getvalue())
        self.assertIn("login", stream.getvalue())
        self.assertFalse(any(c["argv"][0] in ("exec", "update") for c in read_fake_log(log)))

    def test_mismatched_trial_does_not_pass(self):
        def simulate(command, **kwargs):
            data = {"success": True, "binary": "cli", "install_method": "standalone",
                    "execution_status": "not_run", "model": "other-model", "effort": "high"}
            Path(command[command.index("--result-json") + 1]).write_text(json.dumps(data))
            return subprocess.CompletedProcess(command, 0)

        with patch("install.git"), patch("install.subprocess.run", side_effect=simulate):
            with self.assertRaisesRegex(install.Stop, "試跑"):
                install.validate(self.target, True)
