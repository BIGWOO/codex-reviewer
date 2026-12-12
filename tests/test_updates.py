from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.helpers import init_git_fixture, make_fake_codex, read_fake_log, run_cli


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in os.sys.path:
    os.sys.path.insert(0, str(SCRIPTS))

from codex_reviewer.catalog import CodexBinary  # noqa: E402
from codex_reviewer.updates import prepare_codex_binary  # noqa: E402


class UpdatePolicyTests(unittest.TestCase):
    def discovery_env(
        self, root: Path, binary: Path, *, log_path: Path, cache_path: Path
    ) -> dict[str, str]:
        python_dir = str(
            Path(shutil.which("python3") or sys.executable).resolve().parent
        )
        return {
            "PATH": os.pathsep.join([str(binary.parent), python_dir]),
            "HOME": str(root / "home"),
            "CODEX_HOME": str(root / "home" / ".codex"),
            "CODEX_INSTALL_DIR": str(root / "home" / ".local" / "bin"),
            "CODEX_REVIEWER_UPDATE_CACHE": str(cache_path),
            "FAKE_CODEX_LOG": str(log_path),
            "CODEX_REVIEWER_AUTO_UPDATE": "0",
            "CODEX_REVIEWER_CODEX_BIN": "",
        }

    def test_npm_binary_updates_through_its_own_codex_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(
                root / "node_modules" / "@openai" / "codex", "0.143.0"
            )
            log_path = root / "calls.json"
            cache_path = root / "cache" / "update.json"
            env = self.discovery_env(
                root, binary, log_path=log_path, cache_path=cache_path
            )
            env["FAKE_CODEX_UPDATE_VERSION"] = "0.178.0"
            with mock.patch.dict(os.environ, env, clear=False):
                selected, outcome = prepare_codex_binary(force_update=True)
            calls = read_fake_log(log_path)

        self.assertEqual(selected.install_method, "npm")
        self.assertEqual(selected.version, (0, 178, 0))
        self.assertTrue(outcome.checked)
        self.assertTrue(outcome.updated)
        self.assertIn(["update"], [call["argv"] for call in calls])

    def test_fresh_cache_skips_repeated_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(
                root / ".codex" / "packages" / "standalone" / "releases" / "0.177.3",
                "0.177.3",
            )
            log_path = root / "calls.json"
            cache_path = root / "cache" / "update.json"
            env = self.discovery_env(
                root, binary, log_path=log_path, cache_path=cache_path
            )
            env["CODEX_REVIEWER_AUTO_UPDATE"] = "1"
            with mock.patch.dict(os.environ, env, clear=False):
                first_binary, first = prepare_codex_binary(force_update=True)
                second_binary, second = prepare_codex_binary()
            calls = read_fake_log(log_path)

        self.assertEqual(first_binary.path, second_binary.path)
        self.assertTrue(first.checked)
        self.assertTrue(second.cache_hit)
        self.assertEqual(
            sum(call["argv"] == ["update"] for call in calls),
            1,
        )

    def test_explicit_binary_is_never_modified_automatically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root, "0.177.3")
            log_path = root / "calls.json"
            cache_path = root / "cache" / "update.json"
            env = self.discovery_env(
                root, binary, log_path=log_path, cache_path=cache_path
            )
            with mock.patch.dict(os.environ, env, clear=False):
                selected, outcome = prepare_codex_binary(str(binary), force_update=True)
            calls = read_fake_log(log_path)

        self.assertEqual(selected.path, str(binary.resolve()))
        self.assertEqual(outcome.skipped_reason, "explicit binary override")
        self.assertNotIn(["update"], [call["argv"] for call in calls])

    def test_missing_cli_bootstraps_standalone(self) -> None:
        missing = CodexBinary(requested="codex", path=None, error="missing")
        installed = CodexBinary(
            requested="codex",
            path="/tmp/standalone/codex",
            version_text="codex-cli 0.178.0",
            version=(0, 178, 0),
            install_method="standalone",
        )
        completed = subprocess.CompletedProcess([], 0, stdout="ok", stderr="")
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache" / "update.json"
            with (
                mock.patch.dict(
                    os.environ,
                    {"CODEX_REVIEWER_UPDATE_CACHE": str(cache), "CODEX_REVIEWER_CODEX_BIN": ""},
                    clear=False,
                ),
                mock.patch(
                    "codex_reviewer.updates.CodexBinary.discover",
                    side_effect=[missing, installed],
                ),
                mock.patch(
                    "codex_reviewer.updates._run_update", return_value=completed
                ) as run_update,
            ):
                selected, outcome = prepare_codex_binary(force_update=True)

        self.assertEqual(selected.install_method, "standalone")
        self.assertTrue(outcome.bootstrapped)
        self.assertTrue(outcome.checked)
        command = list(run_update.call_args.args[0])
        self.assertTrue("install.sh" in command[-1] or "install.ps1" in command[-1])

    def test_update_failure_keeps_compatible_selected_binary(self) -> None:
        selected = CodexBinary(
            requested="codex",
            path="/tmp/standalone/codex",
            version_text="codex-cli 0.177.3",
            version=(0, 177, 3),
            install_method="standalone",
        )
        failed = subprocess.CompletedProcess([], 2, stdout="", stderr="offline")
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache" / "update.json"
            with (
                mock.patch.dict(
                    os.environ,
                    {"CODEX_REVIEWER_UPDATE_CACHE": str(cache), "CODEX_REVIEWER_AUTO_UPDATE": "1", "CODEX_REVIEWER_CODEX_BIN": ""},
                    clear=False,
                ),
                mock.patch(
                    "codex_reviewer.updates.CodexBinary.discover",
                    return_value=selected,
                ),
                mock.patch(
                    "codex_reviewer.updates._run_update", return_value=failed
                ) as run_update,
            ):
                binary, outcome = prepare_codex_binary(force_update=True)
                _, backed_off = prepare_codex_binary()

        self.assertEqual(binary.path, selected.path)
        self.assertEqual(binary.version, (0, 177, 3))
        self.assertIsNotNone(outcome.error)
        self.assertTrue(outcome.warnings)
        self.assertEqual(backed_off.skipped_reason, "recent update failure backoff")
        self.assertEqual(run_update.call_count, 1)

    def test_default_leaves_missing_cli_untouched(self) -> None:
        missing = CodexBinary(requested="codex", path=None, error="missing")
        installed = CodexBinary(
            requested="codex", path="/tmp/standalone/codex",
            version_text="codex-cli 0.177.3", version=(0, 177, 3),
            install_method="standalone",
        )
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.dict(os.environ, {"CODEX_REVIEWER_UPDATE_CACHE": str(Path(tmp) / "cache.json")}, clear=True),
                mock.patch("codex_reviewer.updates.CodexBinary.discover", side_effect=[missing, installed]),
                mock.patch("codex_reviewer.updates._run_update", return_value=subprocess.CompletedProcess([], 0, "ok", "")) as update,
            ):
                binary, outcome = prepare_codex_binary()
        self.assertFalse(binary.supported)
        self.assertFalse(outcome.bootstrapped)
        self.assertFalse(outcome.enabled)
        update.assert_not_called()

    def test_explicit_update_check_upgrades_old_version_with_fresh_cache(self) -> None:
        from codex_reviewer.updates import _write_cache
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root / "node_modules" / "@openai" / "codex", "0.159.2")
            log = root / "calls.json"
            cache = root / "cache.json"
            env = self.discovery_env(root, binary, log_path=log, cache_path=cache)
            env["FAKE_CODEX_UPDATE_VERSION"] = "0.177.3"
            with mock.patch.dict(os.environ, env, clear=False):
                _write_cache(cache, CodexBinary.discover())
                selected, outcome = prepare_codex_binary(check_updates=True)
            self.assertEqual(selected.version, (0, 177, 3))
            self.assertTrue(outcome.attempted)
            self.assertFalse(outcome.cache_hit)
            self.assertTrue(any(c["argv"] == ["update"] for c in read_fake_log(log)))

    def test_below_minimum_cli_never_runs_inference(self) -> None:
        cases = (
            (["--update-check"], "0.177.3", True),
            ([], "0.177.3", False),
            ([], "0.159.2", False),
            (["--no-update-check"], "0.177.3", False),
            (["--dry-run"], "0.177.3", False),
            (["--codex-bin"], "0.177.3", False),
        )
        for mode in ("doctor", "custom"):
            for flags, target_version, expected in cases:
                with self.subTest(mode=mode, flags=flags, target=target_version), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    repo = init_git_fixture(root / "repo")
                    binary = make_fake_codex(root / "node_modules" / "@openai" / "codex", "0.159.2")
                    log = root / "calls.json"
                    env = self.discovery_env(root, binary, log_path=log, cache_path=root / "cache.json")
                    env["FAKE_CODEX_UPDATE_VERSION"] = target_version
                    env["PATH"] += os.pathsep + str(Path(shutil.which("git")).parent)
                    actual_flags = [*flags, str(binary)] if flags == ["--codex-bin"] else flags
                    target = ["review"] if mode == "custom" else []
                    result = run_cli(mode, *target, "--cd", str(repo), *actual_flags, env=env)
                    self.assertEqual(result.returncode == 0, expected, result.stdout + result.stderr)
                    calls = read_fake_log(log)
                    self.assertEqual(any("exec" in c["argv"] for c in calls), expected and mode == "custom")
                    if expected:
                        upgrade = next(i for i, call in enumerate(calls) if call["argv"] == ["update"])
                        later = next(i for i, call in enumerate(calls) if "debug" in call["argv"])
                        self.assertLess(upgrade, later)
                    else:
                        self.assertIn("0.177.3", result.stdout + result.stderr)

    def test_update_opt_in_matrix(self) -> None:
        # Observe real fake-CLI calls, not just the parsed flag value.
        cases = [
            (None, None, False, False),
            ("1", None, False, True),
            ("0", True, False, True),
            ("0", None, True, True),
            ("1", False, False, False),
            ("1", False, True, False),
        ]
        for env_value, check, force, expected in cases:
            with self.subTest(env=env_value, check=check, force=force), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                binary = make_fake_codex(root / "node_modules" / "@openai" / "codex")
                log = root / "calls.json"
                env = self.discovery_env(root, binary, log_path=log, cache_path=root / "cache.json")
                if env_value is None:
                    env.pop("CODEX_REVIEWER_AUTO_UPDATE")
                else:
                    env["CODEX_REVIEWER_AUTO_UPDATE"] = env_value
                with mock.patch.dict(os.environ, env, clear=True):
                    _, outcome = prepare_codex_binary(check_updates=check, force_update=force)
                self.assertEqual(outcome.attempted, expected)
                self.assertEqual(any(c["argv"] == ["update"] for c in read_fake_log(log)), expected)

    def test_cli_diagnostics_and_review_update_policy(self) -> None:
        cases = [
            ("doctor", [], "1", True),
            ("doctor", ["--update-check"], "0", True),
            ("doctor", ["--force-update-check"], "0", True),
            ("doctor", ["--dry-run", "--force-update-check"], "1", False),
            ("native-review", ["--uncommitted"], "0", False),
            ("native-review", ["--uncommitted", "--update-check"], "0", True),
            ("native-review", ["--uncommitted", "--no-update-check"], "1", False),
            ("native-review", ["--uncommitted", "--dry-run"], "1", False),
            ("native-review", ["--uncommitted", "--dry-run", "--force-update-check"], "1", False),
        ]
        for mode, flags, env_value, expected in cases:
            with self.subTest(mode=mode, flags=flags), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                repo = init_git_fixture(root / "repo")
                binary = make_fake_codex(root / "node_modules" / "@openai" / "codex")
                log = root / "calls.json"
                env = self.discovery_env(root, binary, log_path=log, cache_path=root / "cache.json")
                env["CODEX_REVIEWER_AUTO_UPDATE"] = env_value
                # Keep git available while the fake npm binary remains first in PATH.
                env["PATH"] += os.pathsep + str(Path(shutil.which("git")).parent)
                result = run_cli(mode, "--cd", str(repo), *flags, env=env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                calls = read_fake_log(log)
                self.assertEqual(any(c["argv"] == ["update"] for c in calls), expected)
                if mode == "doctor" or "--dry-run" in flags:
                    self.assertFalse(any("exec" in c["argv"] for c in calls))

    def test_direct_reviewer_dry_run_never_updates(self) -> None:
        from codex_reviewer.reviewer import CodexReviewer
        missing = CodexBinary(requested="codex", path=None, error="missing")
        with (
            mock.patch("codex_reviewer.updates.CodexBinary.discover", return_value=missing),
            mock.patch("codex_reviewer.updates._run_update") as update,
        ):
            reviewer = CodexReviewer(dry_run=True, update_check=True, force_update_check=True)
        self.assertFalse(reviewer.update_outcome.enabled)
        update.assert_not_called()


if __name__ == "__main__":
    unittest.main()
