from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from tests.helpers import init_git_fixture, make_fake_codex, read_fake_log, run_cli


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in os.sys.path:
    os.sys.path.insert(0, str(SCRIPTS))

from codex_reviewer.catalog import (  # noqa: E402
    CODEX_BIN_ENV,
    PRESET_EFFORTS,
    CodexBinary,
    ModelCatalog,
    ModelInfo,
    PresetResolutionError,
    resolve_model_selection,
)


def model(slug: str, efforts: tuple[str, ...], *, fast: bool = False) -> ModelInfo:
    return ModelInfo.from_payload(
        {
            "slug": slug,
            "display_name": slug,
            "supported_reasoning_levels": [{"effort": effort} for effort in efforts],
            "context_window": 372000,
            "max_context_window": 372000,
            "additional_speed_tiers": ["fast"] if fast else [],
            "service_tiers": [],
        }
    )


class CodexBinaryTests(unittest.TestCase):
    def isolated_cli_env(self, root: Path) -> dict[str, str]:
        tools = root / "bin"
        tools.mkdir()
        (tools / "python3").symlink_to(sys.executable)
        (tools / "git").symlink_to(shutil.which("git"))
        return {
            "HOME": str(root), "CODEX_HOME": str(root), "CODEX_INSTALL_DIR": str(root / "missing"),
            "CODEX_REVIEWER_CODEX_BIN": "", "CODEX_REVIEWER_AUTO_UPDATE": "0",
            "PROBE_LOG": str(root / "probes"), "FAKE_CODEX_LOG": str(root / "calls"),
            "PATH": str(tools),
        }

    def test_review_and_doctor_skip_node_and_npm_with_supported_standalone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            standalone = make_fake_codex(root / "packages" / "standalone")
            env = self.isolated_cli_env(root)
            env["CODEX_INSTALL_DIR"] = str(standalone.parent)
            wrappers = root / "node_modules" / "@openai" / "codex" / "bin"
            wrappers.mkdir(parents=True)
            for name in ("npm", "node", "codex"):
                executable = wrappers / name
                executable.write_text('#!/bin/sh\necho "$0" >> "$PROBE_LOG"\nexit 1\n')
                executable.chmod(0o755)
            # The npm launcher is first on PATH. Standalone is discoverable by location only.
            env["PATH"] = os.pathsep.join([str(wrappers), env["PATH"]])
            for args in (["doctor"], ["doctor", "--codex-bin", str(standalone)],
                         ["review", "--commit", "HEAD"], ["review", "--dry-run", "--commit", "HEAD"]):
                result = run_cli(*args, "--cd", str(repo), "--result-json", str(root / "result.json"), env=env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads((root / "result.json").read_text())["binary"],
                                 str(standalone.resolve()))
                self.assertFalse((root / "probes").exists(), args)

    def test_extensionless_node_launcher_is_only_used_as_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = init_git_fixture(root / "repo")
            env = self.isolated_cli_env(root)
            standalone = make_fake_codex(root / "packages" / "standalone")
            env["CODEX_INSTALL_DIR"] = str(standalone.parent)
            target = make_fake_codex(root / "node_modules" / "@openai" / "codex", "0.178.0")
            target = target.rename(target.with_name("codex.js"))
            launcher = root / "bin" / "codex"
            launcher.write_text(f'#!/bin/sh\nexec node "$HOME/{target.relative_to(root)}" "$@"\n')
            launcher.chmod(0o755)
            node = root / "bin" / "node"
            node.write_text('#!/bin/sh\necho "$1" >> "$PROBE_LOG"\nexec "$@"\n')
            node.chmod(0o755)
            output = root / "result.json"
            for args in (["doctor"], ["review", "--commit", "HEAD"]):
                result = run_cli(*args, "--cd", repo, "--result-json", output, env=env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads(output.read_text())["binary"], str(standalone))
                self.assertFalse((root / "probes").exists(), args)

            (standalone.parent / ".fake_version").write_text("0.159.3")
            result = run_cli("doctor", "--cd", repo, "--result-json", output, env=env)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads(output.read_text())
            self.assertEqual(report["binary"], str(launcher))
            self.assertEqual(report["install_method"], "npm")
            self.assertIn(str(target), (root / "probes").read_text())

    def test_doctor_reports_all_inspected_npm_versions_without_rechecking(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = init_git_fixture(root / "repo")
            env = self.isolated_cli_env(root)
            package = root / "node_modules" / "@openai" / "codex"
            older = make_fake_codex(package, "0.177.3")
            newer = make_fake_codex(package, "0.178.0")
            env["PATH"] = os.pathsep.join([str(older.parent), str(newer.parent), env["PATH"]])
            output = root / "result.json"
            result = run_cli("doctor", "--cd", repo, "--result-json", output, env=env)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads(output.read_text())
            drift = next(c for c in report["diagnostics"] if c["name"] == "binary_drift")
            self.assertEqual(drift["status"], "warn")
            self.assertEqual(drift["detail"]["selected"], str(newer))
            candidates = drift["detail"]["path_candidates"]
            self.assertEqual([c["version"] for c in candidates], ["codex-cli 0.177.3", "codex-cli 0.178.0"])
            calls = read_fake_log(root / "calls")
            self.assertEqual(sum(c["argv"] == ["--version"] for c in calls), 2)

    def test_npm_fallback_only_queries_global_prefix_when_path_is_insufficient(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            standalone = make_fake_codex(root / "packages" / "standalone")
            launcher = make_fake_codex(root / "node_modules" / "@openai" / "codex", "0.178.0")
            with mock.patch.dict(os.environ, {CODEX_BIN_ENV: ""}), \
                    mock.patch.object(CodexBinary, "_path_candidates", return_value=[str(launcher), str(standalone)]), \
                    mock.patch.object(CodexBinary, "_npm_global_candidates") as lookup:
                self.assertEqual(CodexBinary.discover().path, str(standalone.resolve()))
                self.assertEqual(CodexBinary.discover(str(launcher)).path, str(launcher.resolve()))
                (standalone.parent / ".fake_version").write_text("0.159.3")
                self.assertEqual(CodexBinary.discover().path, str(launcher.resolve()))
                lookup.assert_not_called()
            with mock.patch.dict(os.environ, {CODEX_BIN_ENV: ""}), \
                    mock.patch.object(CodexBinary, "_path_candidates", return_value=[str(standalone)]), \
                    mock.patch.object(CodexBinary, "_npm_global_candidates", return_value=[str(launcher)]) as lookup:
                self.assertEqual(CodexBinary.discover().path, str(launcher.resolve()))
                lookup.assert_called_once_with()

    def test_path_discovery_selects_highest_stable_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = make_fake_codex(root / "old", "0.142.5")
            stable = make_fake_codex(root / "stable", "0.177.3")
            alpha = make_fake_codex(root / "alpha", "0.178.0-alpha.1")
            python_dir = str(
                Path(shutil.which("python3") or sys.executable).resolve().parent
            )
            path = os.pathsep.join(
                [str(old.parent), str(alpha.parent), str(stable.parent), python_dir]
            )
            with mock.patch.dict(
                os.environ,
                {
                    "PATH": path,
                    "HOME": str(root / "home"),
                    "CODEX_HOME": str(root / "home" / ".codex"),
                    "CODEX_INSTALL_DIR": str(root / "home" / ".local" / "bin"),
                },
                clear=False,
            ):
                resolved = CodexBinary.discover()

        self.assertEqual(Path(resolved.path or "").resolve(), stable.resolve())
        self.assertEqual(resolved.version, (0, 177, 3))

    def test_newer_standalone_wins_over_npm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            npm_binary = make_fake_codex(
                root / "node_modules" / "@openai" / "codex", "0.177.3"
            )
            standalone = make_fake_codex(
                root / ".codex" / "packages" / "standalone" / "releases" / "0.178.0",
                "0.178.0",
            )
            python_dir = str(
                Path(shutil.which("python3") or sys.executable).resolve().parent
            )
            path = os.pathsep.join(
                [str(standalone.parent), str(npm_binary.parent), python_dir]
            )
            with mock.patch.dict(
                os.environ,
                {
                    "PATH": path,
                    "HOME": str(root / "home"),
                    "CODEX_HOME": str(root / "home" / ".codex-empty"),
                    "CODEX_INSTALL_DIR": str(root / "home" / ".local" / "bin"),
                },
                clear=False,
            ):
                resolved = CodexBinary.discover()

        self.assertEqual(Path(resolved.path or "").resolve(), standalone.resolve())
        self.assertEqual(resolved.install_method, "standalone")

    def test_flag_precedes_environment_and_environment_precedes_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path_binary = make_fake_codex(root / "path", "0.177.3")
            env_binary = make_fake_codex(root / "env", "0.178.0")
            flag_binary = make_fake_codex(root / "flag", "0.146.0")
            python_dir = str(
                Path(shutil.which("python3") or sys.executable).resolve().parent
            )
            path = os.pathsep.join([str(path_binary.parent), python_dir])
            with mock.patch.dict(
                os.environ,
                {"PATH": path, CODEX_BIN_ENV: str(env_binary)},
                clear=False,
            ):
                from_env = CodexBinary.discover()
                from_flag = CodexBinary.discover(str(flag_binary))

        self.assertEqual(Path(from_env.path or "").resolve(), env_binary.resolve())
        self.assertEqual(Path(from_flag.path or "").resolve(), flag_binary.resolve())


class CatalogAndPresetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = ModelCatalog(
            models={
                "gpt-6.3-astra": model(
                    "gpt-6.3-astra", ("low", "medium", "high", "xhigh", "max", "ultra"), fast=True,
                ),
                "gpt-6-astra": model(
                    "gpt-6-astra", ("low", "medium", "high", "xhigh", "max", "ultra"), fast=True,
                ),
                "gpt-5.6-sol": model(
                    "gpt-5.6-sol",
                    ("low", "medium", "high", "xhigh", "max", "ultra"),
                    fast=True,
                ),
                "gpt-5.6-terra": model(
                    "gpt-5.6-terra", ("low", "medium", "high", "xhigh", "max", "ultra")
                ),
            }
        )

    def test_presets_choose_expected_model_and_effort(self) -> None:
        expected = {
            "quick": ("gpt-6.3-astra", "medium"),
            "standard": ("gpt-6.3-astra", "high"),
            "deep": ("gpt-6.3-astra", "xhigh"),
            "ultra": ("gpt-6.3-astra", "ultra"),
        }
        for preset, pair in expected.items():
            with self.subTest(preset=preset):
                selection = resolve_model_selection(preset, self.catalog)
                self.assertEqual((selection.model, selection.effort), pair)

    def test_every_preset_requires_default_model_without_substitution(self) -> None:
        alternatives = ModelCatalog(models={"gpt-6-astra": self.catalog.models["gpt-6-astra"]})
        for preset in PRESET_EFFORTS:
            with self.subTest(preset=preset), self.assertRaises(PresetResolutionError):
                resolve_model_selection(preset, alternatives)

    def test_required_effort_failure_does_not_select_another_model(self) -> None:
        partial = ModelCatalog(models={
            "gpt-6.3-astra": model("gpt-6.3-astra", ("low", "medium")),
            "gpt-6-astra": self.catalog.models["gpt-6-astra"],
        })
        with self.assertRaises(PresetResolutionError):
            resolve_model_selection("standard", partial)

    def test_catalog_failure_never_launches_an_unverified_model(self) -> None:
        unavailable = ModelCatalog(error="refresh and bundled catalog failed", source="unavailable")
        for kwargs in ({}, {"explicit_model": "gpt-6.3-astra"}, {"explicit_effort": "high"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(PresetResolutionError):
                resolve_model_selection("standard", unavailable, **kwargs)

    def test_alternative_model_rejected_even_when_explicit(self) -> None:
        alternatives = ModelCatalog(models={"gpt-6-astra": self.catalog.models["gpt-6-astra"]})
        with self.assertRaises(PresetResolutionError):
            resolve_model_selection("standard", alternatives, explicit_model="gpt-6-astra")
        with self.assertRaises(PresetResolutionError):
            resolve_model_selection("standard", alternatives, explicit_effort="high")

    def test_retired_model_is_rejected_even_when_catalog_advertises_it(self) -> None:
        retired = "gpt-5.5"
        catalog = ModelCatalog(models={retired: model(retired, ("high",))})
        with self.assertRaisesRegex(PresetResolutionError, "retired"):
            resolve_model_selection("standard", catalog, explicit_model=retired)

    def test_retired_model_is_filtered_from_loaded_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = make_fake_codex(root)
            payload = {"models": [{"slug": "gpt-6.3-astra", "supported_reasoning_levels": [{"effort": "high"}]}, {"slug": "gpt-5.5"}]}
            (fake.parent / ".fake_catalog.json").write_text(json.dumps(payload), encoding="utf-8")
            catalog = ModelCatalog.load(CodexBinary.discover(str(fake)))
        self.assertIsNone(catalog.get("gpt-5.5"))
        self.assertIsNotNone(catalog.get("gpt-6.3-astra"))

    def test_model_alias_and_effort_validation(self) -> None:
        for model_name in ("gpt-5.6", "gpt-5.6-sol", "gpt-6-astra"):
            with self.assertRaises(PresetResolutionError):
                resolve_model_selection("standard", self.catalog, explicit_model=model_name)
        with self.assertRaises(PresetResolutionError):
            resolve_model_selection(
                "standard",
                self.catalog,
                explicit_model="gpt-6.3-astra",
                explicit_effort="unsupported",
            )

    def test_fast_tier_is_read_from_catalog(self) -> None:
        sol = self.catalog.models["gpt-5.6-sol"]
        self.assertIn("fast", sol.service_tiers)

    def test_refreshed_catalog_falls_back_to_bundled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = make_fake_codex(root)
            (fake.parent / ".fake_refresh_error").touch()
            log_path = root / "calls.json"
            binary = CodexBinary.discover(str(fake))
            with mock.patch.dict(
                os.environ, {"FAKE_CODEX_LOG": str(log_path)}, clear=False
            ):
                catalog = ModelCatalog.load(binary)
            calls = read_fake_log(log_path)

        self.assertEqual(catalog.source, "bundled")
        self.assertIn("gpt-5.6-sol", catalog.models)
        self.assertTrue(catalog.warnings)
        model_calls = [call["argv"] for call in calls if "debug" in call["argv"]]
        self.assertEqual(len(model_calls), 2)
        self.assertNotIn("--bundled", model_calls[0])
        self.assertIn("--bundled", model_calls[1])

    def test_invalid_refreshed_and_bundled_catalog_is_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = make_fake_codex(Path(tmp))
            (fake.parent / ".fake_invalid_catalog").touch()
            catalog = ModelCatalog.load(CodexBinary.discover(str(fake)))

        self.assertEqual(catalog.source, "unavailable")
        self.assertFalse(catalog.models)
        self.assertIn("bundled catalog failed", catalog.error or "")


if __name__ == "__main__":
    unittest.main()
