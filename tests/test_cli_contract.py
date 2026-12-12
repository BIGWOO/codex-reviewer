from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from tests.helpers import init_git_fixture, make_fake_codex, read_fake_log, run_cli


class CliContractTests(unittest.TestCase):
    def test_help_lists_v2_surface(self) -> None:
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for review_type in (
            "native-review",
            "bounded-review",
            "security",
            "performance",
            "architecture",
            "quality",
            "diff",
            "focused",
            "custom",
        ):
            self.assertIn(review_type, result.stdout)
        for token in (
            "structured-review",
            "doctor",
            "--codex-bin",
            "--preset",
            "--instructions",
            "--strict-config",
            "--fast",
            "--dry-run",
            "--result-json",
            "--scope-manifest",
            "--bounded-scope",
            "--evidence-json",
            "--enforce-gate",
            "--max-tool-calls",
            "--max-jsonl-bytes",
            "--no-update-check",
            "--force-update-check",
        ):
            self.assertIn(token, result.stdout)

    def test_explicit_binary_below_minimum_fails_with_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary = make_fake_codex(Path(tmp), version="0.143.0")
            result = run_cli("--codex-bin", str(binary), "doctor")

        self.assertNotEqual(result.returncode, 0)
        diagnostics = result.stdout + result.stderr
        self.assertIn(str(binary.resolve()), diagnostics)
        self.assertIn("0.143.0", diagnostics)
        self.assertIn("0.177.3", diagnostics)

    def test_native_prompt_uses_stdin_and_sanitized_argv(self) -> None:
        secret = "SECRET-NATIVE-PROMPT-42"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--model",
                "gpt-6.3-astra",
                "--reasoning-effort",
                "high",
                "--skip-git-repo-check",
                "native-review",
                secret,
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(log_path.exists(), result.stderr)
            calls = read_fake_log(log_path)

        execution = calls[-1]
        self.assertNotIn(secret, execution["argv"])
        self.assertEqual(execution["stdin"], secret)
        argv = execution["argv"]
        self.assertIn("exec", argv)
        self.assertIn("review", argv)
        self.assertIn("read-only", argv)
        self.assertIn("never", argv)
        self.assertTrue(any("model_reasoning_effort" in value for value in argv))

    def test_generic_outputs_preserve_contract_and_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            raw_path = root / "raw.jsonl"
            last_path = root / "last.txt"
            result_path = root / "result.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--output",
                str(raw_path),
                "--last-message-output",
                str(last_path),
                "--result-json",
                str(result_path),
                "custom",
                "Review this fixture",
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result_path.exists(), result.stderr)
            envelope = json.loads(result_path.read_text(encoding="utf-8"))
            raw_lines = raw_path.read_text(encoding="utf-8").splitlines()
            final_message = last_path.read_text(encoding="utf-8")

        self.assertEqual(result.stdout.strip(), final_message.strip())
        self.assertGreaterEqual(len(raw_lines), 4)
        for line in raw_lines:
            self.assertIsInstance(json.loads(line), dict)
        self.assertEqual(envelope["schema_version"], 2)
        self.assertTrue(envelope["success"])
        for key in (
            "binary",
            "version",
            "scope",
            "model",
            "effort",
            "usage",
            "timeout",
            "timed_out",
            "warnings",
            "sanitized_command",
            "final_result",
            "error",
            "install_method",
            "update",
            "execution_status",
            "review_verdict",
            "gate_status",
            "duration_ms",
            "silence_duration_ms",
            "terminal_event",
            "last_event",
            "event_counts",
            "raw_output_bytes",
            "scope_fingerprint",
            "packet_sha256",
            "prompt_sha256",
            "policy_violation",
        ):
            self.assertIn(key, envelope)
        self.assertEqual(envelope["binary"], str(binary.resolve()))
        self.assertEqual(envelope["version"], "0.177.3")
        self.assertEqual(envelope["scope"]["kind"], "custom")
        self.assertNotIn("Review this fixture", envelope["sanitized_command"])
        self.assertIn("<injected>", envelope["sanitized_command"])
        self.assertNotIn(os.environ.get("PATH", ""), envelope["sanitized_command"])
        self.assertNotIn("output", envelope)
        self.assertNotIn("events", envelope)
        self.assertEqual(envelope["execution_status"], "completed")
        self.assertEqual(envelope["review_verdict"], "not_evaluated")
        self.assertEqual(envelope["gate_status"], "not_evaluated")
        self.assertEqual(envelope["timeout"], 300)
        self.assertEqual(envelope["hard_timeout"], 300)
        self.assertEqual(envelope["idle_timeout"], 180)
        self.assertGreaterEqual(envelope["silence_duration_ms"], 0)
        self.assertEqual(envelope["terminal_event"], "turn.completed")
        self.assertEqual(envelope["last_event"], "turn.completed")
        self.assertGreater(envelope["raw_output_bytes"], 0)
        self.assertGreaterEqual(envelope["event_counts"]["turn.completed"], 1)

    def test_enforce_gate_preserves_final_output_and_uses_gate_exit_codes(self) -> None:
        blocked_result = {
            "findings": [
                {
                    "title": "[P2] Reject unsafe input",
                    "recommendation": "修正輸入檢查", "example": "輸入錯誤格式",
                    "verification": "拒絕錯誤格式", "evidence": "閱讀程式碼",
                    "body": "The input is accepted without validation.",
                    "confidence_score": 0.99,
                    "priority": 2,
                    "code_location": {
                        "absolute_file_path": "/tmp/app.py",
                        "line_range": {"start": 1, "end": 1},
                    },
                }
            ],
            "evidence_gaps": [],
            "overall_correctness": "patch is incorrect",
            "overall_explanation": "A correctness defect remains.",
            "overall_confidence_score": 0.99,
        }
        passed_result = {
            "findings": [],
            "evidence_gaps": [],
            "overall_correctness": "patch is correct",
            "overall_explanation": "No defects found.",
            "overall_confidence_score": 0.99,
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            (repo / "app.py").write_text(
                "def total(values):\n    return 0\n", encoding="utf-8"
            )
            binary = make_fake_codex(root)
            blocked_result["findings"][0]["code_location"]["absolute_file_path"] = str(repo.resolve() / "app.py")
            blocked_path = root / "blocked.json"
            blocked = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--result-json",
                str(blocked_path),
                "--enforce-gate",
                "structured-review",
                "--uncommitted",
                env={"FAKE_CODEX_FINAL": json.dumps(blocked_result)},
            )
            blocked_envelope = json.loads(blocked_path.read_text(encoding="utf-8"))
            compatible = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "structured-review",
                "--uncommitted",
                env={"FAKE_CODEX_FINAL": json.dumps(blocked_result)},
            )
            passed_path = root / "passed.json"
            passed = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--result-json",
                str(passed_path),
                "--enforce-gate",
                "structured-review",
                "--uncommitted",
                env={"FAKE_CODEX_FINAL": json.dumps(passed_result)},
            )
            passed_envelope = json.loads(passed_path.read_text(encoding="utf-8"))

        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        self.assertEqual(compatible.returncode, 0, compatible.stderr)
        self.assertEqual(blocked.stdout.strip(), json.dumps(blocked_result))
        self.assertTrue(blocked_envelope["success"])
        self.assertEqual(blocked_envelope["review_verdict"], "incorrect")
        self.assertEqual(blocked_envelope["gate_status"], "blocked")
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(passed_envelope["review_verdict"], "correct")
        self.assertEqual(passed_envelope["gate_status"], "passed")

    def test_enforce_gate_returns_one_when_review_is_not_evaluated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary = make_fake_codex(Path(tmp))
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--enforce-gate",
                "custom",
                "review",
            )

        self.assertEqual(result.returncode, 1)
        self.assertIn("--enforce-gate", result.stderr)

    def test_result_envelope_events_are_opt_in(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            result_path = root / "result.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--include-events",
                "--result-json",
                str(result_path),
                "custom",
                "review",
            )
            envelope = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(len(envelope["events"]), 4)

    def test_native_scope_and_profile_conflicts_fail_before_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary = make_fake_codex(Path(tmp))
            scope = run_cli(
                "--codex-bin",
                str(binary),
                "native-review",
                "--base",
                "main",
                "--commit",
                "HEAD",
            )
            profile = run_cli(
                "--codex-bin",
                str(binary),
                "--profile",
                "review",
                "--isolated",
                "custom",
                "review",
            )
            title = run_cli(
                "--codex-bin",
                str(binary),
                "native-review",
                "review this",
                "--title",
                "invalid title",
            )

        self.assertNotEqual(scope.returncode, 0)
        self.assertNotEqual(profile.returncode, 0)
        self.assertNotEqual(title.returncode, 0)
        self.assertIn("--commit", title.stderr)

    def test_native_rejects_generic_only_capabilities(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            schema = root / "schema.json"
            schema.write_text("{}", encoding="utf-8")
            image = root / "screen.png"
            image.write_bytes(b"fake")
            cases = {
                "schema": ["--schema", str(schema)],
                "image": ["--image", str(image)],
                "search": ["--search"],
                "ultra": ["--preset", "ultra"],
            }
            for name, extra in cases.items():
                with self.subTest(capability=name):
                    result = run_cli(
                        "--codex-bin",
                        str(binary),
                        *extra,
                        "native-review",
                        "--uncommitted",
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("generic", (result.stdout + result.stderr).lower())

    def test_structured_review_uses_bundled_schema_and_scope_prompt_via_stdin(
        self,
    ) -> None:
        instructions = "CHECK-SEEDED-STRUCTURED-BUG"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            (repo / "app.py").write_text(
                "def total(values):\n    return 0\n", encoding="utf-8"
            )
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--instructions",
                instructions,
                "structured-review",
                "--uncommitted",
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = read_fake_log(log_path)

        execution = next(call for call in reversed(calls) if "exec" in call["argv"])
        argv = execution["argv"]
        self.assertNotIn(
            "review", argv[argv.index("exec") + 1 : argv.index("exec") + 2]
        )
        schema_path = argv[argv.index("--output-schema") + 1]
        self.assertTrue(schema_path.endswith("references/review_output_schema.json"))
        self.assertIn(instructions, execution["stdin"])
        self.assertIn("staged, unstaged, and untracked", execution["stdin"])
        self.assertNotIn(instructions, argv)

    def test_fast_requires_catalog_tier_and_emits_service_tier(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            supported = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--fast",
                "custom",
                "review",
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertEqual(supported.returncode, 0, supported.stderr)
            calls = read_fake_log(log_path)
            unsupported = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--model",
                "gpt-5.6-terra",
                "--fast",
                "custom",
                "review",
            )

        execution = next(call for call in reversed(calls) if "exec" in call["argv"])
        self.assertTrue(
            any(
                "service_tier" in value and "fast" in value
                for value in execution["argv"]
            )
        )
        self.assertNotEqual(unsupported.returncode, 0)

    def test_dry_run_does_not_execute_inference_and_redacts_prompt(self) -> None:
        secret = "DRY-RUN-SECRET-PROMPT"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--dry-run",
                "custom",
                secret,
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = read_fake_log(log_path)

        self.assertFalse(any("exec" in call["argv"] for call in calls))
        self.assertNotIn(secret, result.stdout + result.stderr)
        self.assertIn("read-only", result.stdout)

    def test_doctor_is_explicit_and_never_runs_inference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            result_path = root / "doctor.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--result-json",
                str(result_path),
                "doctor",
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result_path.exists(), result.stderr)
            calls = read_fake_log(log_path)
            envelope = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertFalse(any("exec" in call["argv"] for call in calls))
        self.assertFalse(any("doctor" in call["argv"] for call in calls))
        self.assertTrue(any("login" in call["argv"] and "status" in call["argv"] for call in calls))
        full = next(check for check in envelope["diagnostics"] if check["name"] == "full_diagnostics")
        self.assertEqual(full["status"], "skip")
        self.assertEqual(envelope["schema_version"], 2)
        check_names = {check["name"] for check in envelope["diagnostics"]}
        self.assertTrue(
            {
                "binary_drift",
                "binary",
                "auth_config",
                "catalog",
                "preset_standard",
                "schema",
                "git",
                "macos_read_only_git",
            }
            <= check_names
        )

    def test_full_diagnostics_failure_does_not_mislabel_auth_config(self) -> None:
        doctor_output = {
            "overallStatus": "fail",
            "checks": {
                check_id: {"status": "ok", "summary": "healthy"}
                for check_id in (
                    "auth.credentials",
                    "config.load",
                    "installation",
                    "runtime.provenance",
                )
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            result_path = root / "doctor.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--result-json",
                str(result_path),
                "doctor",
                "--full-diagnostics",
                env={"FAKE_CODEX_DOCTOR_OUTPUT": json.dumps(doctor_output)},
            )
            envelope = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertNotEqual(result.returncode, 0)
        auth = next(
            check for check in envelope["diagnostics"] if check["name"] == "auth_config"
        )
        self.assertEqual(auth["status"], "pass")
        self.assertEqual(auth["detail"]["credentials"]["status"], "pass")
        full = next(check for check in envelope["diagnostics"] if check["name"] == "full_diagnostics")
        self.assertEqual(full["status"], "fail")
        self.assertEqual(full["detail"]["source_overall_status"], "fail")

    def test_output_paths_must_be_distinct(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            same = root / "same.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--output",
                str(same),
                "--result-json",
                str(same),
                "custom",
                "review",
            )
            schema = root / "schema.json"
            schema_content = json.dumps(
                {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                }
            )
            schema.write_text(schema_content, encoding="utf-8")
            schema_collision = run_cli(
                "--codex-bin",
                str(binary),
                "--schema",
                str(schema),
                "--output",
                str(schema),
                "custom",
                "review",
            )
            preserved_schema = schema.read_text(encoding="utf-8")
            hardlink_output = root / "hardlink-output.json"
            os.link(schema, hardlink_output)
            hardlink_collision = run_cli(
                "--codex-bin",
                str(binary),
                "--schema",
                str(schema),
                "--output",
                str(hardlink_output),
                "custom",
                "review",
            )
            preserved_after_hardlink = schema.read_text(encoding="utf-8")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("distinct", (result.stdout + result.stderr).lower())
        self.assertNotEqual(schema_collision.returncode, 0)
        self.assertIn("must not overwrite", schema_collision.stderr)
        self.assertEqual(preserved_schema, schema_content)
        self.assertNotEqual(hardlink_collision.returncode, 0)
        self.assertIn("must not overwrite", hardlink_collision.stderr)
        self.assertEqual(preserved_after_hardlink, schema_content)

    def test_long_context_is_catalog_validated_without_implicit_auto_compaction(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--long-context",
                "--context-window",
                "372000",
                "custom",
                "review",
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = read_fake_log(log_path)
            invalid = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--context-window",
                "872001",
                "--dry-run",
                "custom",
                "review",
            )
            implicit_log = root / "implicit-calls.json"
            implicit = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--long-context",
                "custom",
                "review",
                env={"FAKE_CODEX_LOG": str(implicit_log)},
            )
            self.assertEqual(implicit.returncode, 0, implicit.stderr)
            implicit_execution = next(
                call
                for call in reversed(read_fake_log(implicit_log))
                if "exec" in call["argv"]
            )

        execution = next(call for call in reversed(calls) if "exec" in call["argv"])
        self.assertIn("model_context_window=372000", execution["argv"])
        self.assertFalse(any("auto_compact" in value for value in execution["argv"]))
        self.assertIn("deprecat", result.stderr.lower())
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("872000", invalid.stderr)
        self.assertIn("model_context_window=872000", implicit_execution["argv"])

    def test_catalog_failure_prevents_inference_for_all_selections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            (binary.parent / ".fake_invalid_catalog").touch()
            log_path = root / "calls.json"
            automatic = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "custom",
                "review",
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertNotEqual(automatic.returncode, 0)
            calls = read_fake_log(log_path)
            explicit = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--model",
                "gpt-6.3-astra",
                "custom",
                "review",
            )

        self.assertFalse(any("exec" in call["argv"] for call in calls))
        self.assertIn("catalog", automatic.stderr.lower())
        self.assertNotEqual(explicit.returncode, 0)

    def test_refreshed_catalog_failure_reports_bundled_fallback_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            (binary.parent / ".fake_refresh_error").touch()
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--dry-run",
                "custom",
                "review",
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("bundled", result.stderr.lower())

    def test_structured_invalid_final_output_fails_and_is_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            (repo / "app.py").write_text(
                "def total(values):\n    return 0\n", encoding="utf-8"
            )
            binary = make_fake_codex(root)
            result_path = root / "invalid-structured.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--result-json",
                str(result_path),
                "structured-review",
                "--uncommitted",
                env={"FAKE_CODEX_FINAL": "not-json"},
            )
            envelope = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(envelope["success"])
        self.assertIn("invalid JSON", envelope["error"])
        self.assertEqual(envelope["execution_status"], "completed")
        self.assertEqual(envelope["review_verdict"], "inconclusive")
        self.assertEqual(envelope["gate_status"], "inconclusive")

    def test_structured_missing_final_output_is_not_a_false_green(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            (repo / "app.py").write_text(
                "def total(values):\n    return 0\n", encoding="utf-8"
            )
            binary = make_fake_codex(root)
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "structured-review",
                "--uncommitted",
                env={"FAKE_CODEX_NO_FINAL": "1"},
            )
            custom_schema = root / "custom-schema.json"
            custom_schema.write_text(
                json.dumps(
                    {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["verdict"],
                        "properties": {"verdict": {"type": "string"}},
                    }
                ),
                encoding="utf-8",
            )
            custom_result = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--schema",
                str(custom_schema),
                "structured-review",
                "--uncommitted",
                env={"FAKE_CODEX_NO_FINAL": "1"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("without a final result", result.stderr)
        self.assertNotEqual(custom_result.returncode, 0)
        self.assertIn("without a final result", custom_result.stderr)

    def test_focused_criteria_fragment_is_redacted(self) -> None:
        secret = "FOCUSED-CRITERIA-SECRET"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "focused",
                "module.py",
                secret,
                env={"FAKE_CODEX_STDERR": f"echo {secret}"},
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(secret, result.stdout + result.stderr)

    def test_structured_runtime_validates_each_finding(self) -> None:
        invalid_finding = {
            "findings": [
                {
                    "title": "missing priority prefix",
                    "recommendation": "修正輸入檢查", "example": "輸入錯誤格式",
                    "verification": "拒絕錯誤格式", "evidence": "閱讀程式碼",
                    "body": "bad",
                    "confidence_score": 2,
                    "priority": 2,
                    "code_location": {
                        "absolute_file_path": "relative.py",
                        "line_range": {"start": 9, "end": 2},
                    },
                }
            ],
            "evidence_gaps": [],
            "overall_correctness": "patch is incorrect",
            "overall_explanation": "bad",
            "overall_confidence_score": 0.9,
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            (repo / "app.py").write_text(
                "def total(values):\n    return 0\n", encoding="utf-8"
            )
            binary = make_fake_codex(root)
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "structured-review",
                "--uncommitted",
                env={"FAKE_CODEX_FINAL": json.dumps(invalid_finding)},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("title", result.stderr)

    def test_quick_alias_resolves_astra_medium(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--quick",
                "custom",
                "review",
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = read_fake_log(log_path)

        execution = next(call for call in reversed(calls) if "exec" in call["argv"])
        argv = execution["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "gpt-6.3-astra")
        self.assertTrue(
            any('model_reasoning_effort="medium"' == value for value in argv)
        )

    def test_newer_unverified_binary_warns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary = make_fake_codex(Path(tmp), version="0.178.0")
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--dry-run",
                "custom",
                "review",
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0.178.0", result.stderr)
        self.assertIn("warning", result.stderr.lower())

    def test_large_diff_guard_requires_explicit_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            (repo / "one.txt").write_text("one\n", encoding="utf-8")
            (repo / "two.txt").write_text("two\n", encoding="utf-8")
            binary = make_fake_codex(root)
            blocked = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--max-changed-files",
                "1",
                "--dry-run",
                "structured-review",
                "--uncommitted",
            )
            allowed = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--max-changed-files",
                "1",
                "--allow-large-diff",
                "--dry-run",
                "structured-review",
                "--uncommitted",
            )

        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("large", blocked.stderr.lower())
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_scope_manifest_sizes_every_repository(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = init_git_fixture(root / "first")
            second = init_git_fixture(root / "second")
            (first / "first.txt").write_text("first\n", encoding="utf-8")
            (second / "second.txt").write_text("second\n", encoding="utf-8")
            manifest = root / "scope.json"
            manifest.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "scopes": [
                            {"repo": str(first), "kind": "uncommitted"},
                            {"repo": str(second), "kind": "uncommitted"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            blocked = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(first),
                "--scope-manifest",
                str(manifest),
                "--max-changed-files",
                "1",
                "--dry-run",
                "custom",
                "review declared scope",
            )
            result_path = root / "result.json"
            allowed = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(first),
                "--scope-manifest",
                str(manifest),
                "--max-changed-files",
                "1",
                "--allow-large-diff",
                "--result-json",
                str(result_path),
                "custom",
                "review declared scope",
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            envelope = json.loads(result_path.read_text(encoding="utf-8"))
            execution = next(
                call
                for call in reversed(read_fake_log(log_path))
                if "exec" in call["argv"]
            )

        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("2 files", blocked.stderr)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(envelope["scope"]["metrics"]["changed_files"], 2)
        self.assertEqual(len(envelope["scope"]["manifest"]), 2)
        self.assertIn(str(second.resolve()), execution["argv"])
        self.assertIn(str(first.resolve()), execution["stdin"])
        self.assertIn(str(second.resolve()), execution["stdin"])

    def test_deep_custom_review_requires_sized_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary = make_fake_codex(Path(tmp))
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--skip-git-repo-check",
                "--preset",
                "deep",
                "--dry-run",
                "custom",
                "review broad scope",
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--scope-manifest", result.stderr)

    def test_explicit_max_requires_narrow_scope_and_rejects_large_override(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            (repo / "one.txt").write_text("one\n", encoding="utf-8")
            binary = make_fake_codex(root)
            blocked = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--reasoning-effort",
                "max",
                "--allow-large-diff",
                "--dry-run",
                "structured-review",
                "--uncommitted",
            )
            allowed = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--reasoning-effort",
                "max",
                "--dry-run",
                "structured-review",
                "--uncommitted",
            )

        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("max", blocked.stderr.lower())
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_explicit_max_hard_limit_ignores_configurable_diff_thresholds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            for index in range(16):
                (repo / f"file-{index}.txt").write_text("changed\n", encoding="utf-8")
            binary = make_fake_codex(root)
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--reasoning-effort",
                "max",
                "--max-changed-files",
                "999",
                "--max-diff-lines",
                "999999",
                "--dry-run",
                "structured-review",
                "--uncommitted",
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("15 files", result.stderr)

    def test_review_range_adds_pinned_scope_and_preserves_prompt(self) -> None:
        secret = "PROMPT-MUST-STAY-UNCHANGED"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            from tests.helpers import git

            git(repo, "switch", "-c", "feature")
            (repo / "app.py").write_text(
                "def total(values):\n    return 0\n", encoding="utf-8"
            )
            git(repo, "add", "app.py")
            git(repo, "commit", "-m", "feature")
            binary = make_fake_codex(root)
            log_path = root / "calls.json"
            result_path = root / "result.json"
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--review-range",
                "main..HEAD",
                "--result-json",
                str(result_path),
                "custom",
                secret,
                env={"FAKE_CODEX_LOG": str(log_path)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            execution = next(
                call
                for call in reversed(read_fake_log(log_path))
                if "exec" in call["argv"]
            )
            envelope = json.loads(result_path.read_text(encoding="utf-8"))

        # Preserve caller text while allowing the shared review criteria.
        self.assertTrue(execution["stdin"].startswith(secret + "\n\n"))
        self.assertEqual(execution["stdin"].count(secret), 1)
        self.assertIn("Default review criteria:", execution["stdin"])
        self.assertIn(envelope["scope"]["resolved_value"], execution["stdin"])
        self.assertEqual(envelope["scope"]["preflight_range"], "main..HEAD")
        self.assertEqual(envelope["scope"]["kind"], "custom")

    def test_review_range_cannot_replace_structured_scope_sizing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_fixture(root / "repo")
            (repo / "one.txt").write_text("one\n", encoding="utf-8")
            (repo / "two.txt").write_text("two\n", encoding="utf-8")
            binary = make_fake_codex(root)
            result = run_cli(
                "--codex-bin",
                str(binary),
                "--cd",
                str(repo),
                "--review-range",
                "main..HEAD",
                "--max-changed-files",
                "1",
                "--dry-run",
                "structured-review",
                "--uncommitted",
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--review-range", result.stderr)

    def test_doctor_rejects_malformed_health_output_and_works_outside_repo(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_fake_codex(root)
            malformed = run_cli(
                "--codex-bin",
                str(binary),
                "doctor",
                "--full-diagnostics",
                env={"FAKE_CODEX_DOCTOR_OUTPUT": "not-json"},
            )
            nonrepo = root / "not-a-repo"
            nonrepo.mkdir()
            healthy = run_cli(
                "--codex-bin",
                str(binary),
                "doctor",
                cwd=nonrepo,
            )

        self.assertNotEqual(malformed.returncode, 0)
        self.assertIn("full_diagnostics", malformed.stderr)
        self.assertEqual(healthy.returncode, 0, healthy.stderr)


if __name__ == "__main__":
    unittest.main()
