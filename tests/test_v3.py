from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from tests.helpers import git, init_git_fixture, make_fake_codex, read_fake_log, run_cli

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from codex_reviewer import BoundedPacket, CodexReviewer, GitInspector, ReviewScope, build_bounded_packet
from codex_reviewer.bounded import _GitPacketBuilder, BoundedScopeError
from codex_reviewer.locations import validate_locations
from codex_reviewer.schema import bundled_error
from codex_reviewer.runner import extract_final
from codex_reviewer.report import presentation, html_report, markdown, locate, recheck_scope
from codex_reviewer.gate import derive_bundled_gate

CLEAN = {
    "findings": [],
    "overall_correctness": "patch is correct",
    "overall_explanation": "未發現需要修正的問題。",
    "overall_confidence_score": 0.98,
    "evidence_gaps": [],
}


def example_result(repo):
    def finding(priority, title, path, line, body, example, fix, check, evidence):
        return dict(
            priority=priority,
            title=f"[P{priority}] {title}",
            body=body,
            example=example,
            recommendation=fix,
            verification=check,
            evidence=evidence,
            confidence_score=0.95,
            code_location={
                "absolute_file_path": str(repo / path),
                "line_range": {"start": line, "end": line},
            },
        )

    return {
        "overall_correctness": "patch is incorrect",
        "overall_confidence_score": 0.95,
        "overall_explanation": "先處理重複入帳。付款平台有時會重送通知，目前每收到一次，系統就會再發一筆回饋金。",
        "evidence_gaps": [],
        "findings": [
            finding(
                1,
                "會員只消費一次，卻可能領到兩次回饋金",
                "rewards.py",
                2,
                "平台沒收到回覆時，可能再送一次同一筆付款通知。系統會把兩次通知當成兩筆消費，會員的餘額就會比應得的多。",
                "一筆訂單應回饋 50 元。通知重送一次，會員就會拿到 100 元。",
                "用訂單編號核對，每筆訂單只發一次回饋。即使兩則通知同時送到，也只能有一筆入帳。",
                "同一訂單連送兩次，再同時送兩次，最後都只入帳 50 元。",
                "閱讀程式碼。每次收到通知都會增加餘額，程式沒有記下哪筆訂單已經發過回饋。",
            ),
            finding(
                2,
                "訂單已取消，會員仍會收到回饋金",
                "rewards.py",
                1,
                "延遲送達的付款通知可能比取消通知更晚到。系統沒有先確認訂單是否還有效。",
                "下午兩點取消訂單，兩點零一分才收到付款通知，回饋仍會入帳。",
                "發放前核對最新訂單狀態，已取消的訂單不再入帳。",
                "先取消訂單再送付款通知，確認餘額不變。",
                "閱讀程式碼。發放流程沒有讀取訂單狀態。",
            ),
            finding(
                3,
                "回饋還在處理，畫面就顯示「已入帳」",
                "receipt.py",
                2,
                "會員可能在付款後立刻查餘額，卻找不到畫面上說已經收到的回饋。",
                "付款成功後還要等一分鐘才會入帳，這段時間應顯示處理中。",
                "回饋尚未入帳時顯示「處理中」，入帳後再更新。",
                "分別用處理中和已入帳的訂單核對顯示文字。",
                "閱讀程式碼。收據固定回傳已入帳，沒有檢查發放狀態。",
            ),
        ],
    }


class V3Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.repo = init_git_fixture(self.root / "repo")
        self.binary = make_fake_codex(self.root)
        self.log = self.root / "log.json"
        self.receipt = self.root / "receipt.json"
        self.env = {"FAKE_CODEX_LOG": str(self.log)}
        (self.repo / "rewards.py").write_text("def issue():\n    credit()\n")
        (self.repo / "receipt.py").write_text("def label():\n    return 'sent'\n")
        self.payload = example_result(self.repo)
        self.scope = {"version": 1, "kind": "uncommitted_diff", "files": ["rewards.py"]}

    def cli(self, *args, payload=None, **env):
        return run_cli(
            *args,
            "--cd",
            str(self.repo),
            "--codex-bin",
            str(self.binary),
            env={**self.env, "FAKE_CODEX_FINAL": json.dumps(payload or self.payload), **env},
        )

    def inspect(self, *args, payload=None):
        proc = self.cli("review", "--result-json", str(self.receipt), *args, payload=payload)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(self.receipt.read_text(encoding="utf-8"))

    def test_merge_sizing_and_packet_match_first_parent(self):
        git(self.repo, "switch", "-c", "feature")
        git(self.repo, "add", "rewards.py")
        git(self.repo, "commit", "-m", "feature")
        git(self.repo, "switch", "main")
        git(self.repo, "add", "receipt.py")
        git(self.repo, "commit", "-m", "receipt")
        git(self.repo, "merge", "--no-ff", "feature", "-m", "merge")
        metrics = GitInspector(str(self.repo)).metrics(ReviewScope("commit", "HEAD"))
        self.assertEqual(metrics.paths, ["rewards.py"])
        self.assertEqual(metrics.changed_lines, 2)
        packet = build_bounded_packet(
            str(self.repo), dict(self.scope, kind="commit_diff", commit="HEAD")
        )
        patch = json.loads(packet.prompt)["files"][0]["patch"]
        self.assertIn("+    credit()", patch)
        self.assertNotIn("receipt.py", patch)
        self.assertNotEqual(self.cli("native", "--commit", "HEAD").returncode, 0)
        data = self.inspect("--commit", "HEAD", payload=CLEAN)
        sha = git(self.repo, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(data["scope"]["resolved_value"], sha)
        prompt = read_fake_log(self.log)[-1]["stdin"]
        self.assertIn(sha, prompt)
        self.assertIn("first parent", prompt)

    def test_root_and_subdirectory_share_lock_and_scope(self):
        child = self.repo / "subdir"
        child.mkdir()
        reviewer = CodexReviewer(cwd=str(child), codex_bin=str(self.binary), dry_run=True)
        data = reviewer.structured_review(uncommitted=True)
        self.assertTrue(data["success"], data["error"])
        self.assertEqual(reviewer._resource_roots, [str(self.repo)])
        self.assertEqual(data["scope"]["metrics"]["changed_files"], 2)

    def test_formal_gate_rejects_incompatible_flags_without_launch(self):
        for flags in [
            ("--quick",),
            ("--preset", "quick"),
            ("--reasoning-effort", "medium"),
            ("--text",),
            ("--dry-run",),
            ("--schema", "no.json"),
        ]:
            with self.subTest(flags=flags):
                result = self.cli("review", "--enforce-gate", *flags)
                self.assertEqual(result.returncode, 1)
                self.assertIn("--enforce-gate", result.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.inspect("--quick", payload=CLEAN)["gate_status"], "not_evaluated")

    def test_model_and_effort_cannot_bypass_catalog(self):
        for mode in ("review", "doctor"):
            result = self.cli(mode, "--model", "gpt-5.6-sol")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("gpt-6.3-astra", result.stderr)
        self.assertNotEqual(self.cli("review", "--reasoning-effort", "persistent").returncode, 0)
        self.assertFalse(any("exec" in call["argv"] for call in read_fake_log(self.log)))

    def test_bounded_python_and_cli_apply_identical_limits(self):
        scope_path = self.root / "scope.json"
        scope_path.write_text(json.dumps(self.scope))
        packet = build_bounded_packet(str(self.repo), self.scope)
        reviewer = CodexReviewer(cwd=str(self.repo), codex_bin=str(self.binary), dry_run=True)
        data = reviewer.bounded_review(packet)
        cli = self.inspect("--bounded-scope", str(scope_path), "--dry-run")
        for key in (
            "model",
            "effort",
            "timeout",
            "idle_timeout",
            "sanitized_command",
            "prompt_sha256",
        ):
            self.assertEqual(data[key], cli[key])
        self.assertEqual((data["timeout"], data["idle_timeout"]), (600, 0))
        self.assertIn("--ignore-user-config", data["sanitized_command"])
        self.assertFalse(reviewer.ignore_user_config)
        for options in (
            dict(ignore_rules=True),
            dict(json_output=False),
            dict(max_tool_calls=1),
            dict(max_jsonl_bytes=262145),
            dict(add_dirs=[str(self.root)]),
            dict(search=True),
            dict(profile="expand"),
            dict(schema_file="other"),
        ):
            runner = CodexReviewer(
                cwd=str(self.repo), codex_bin=str(self.binary), dry_run=True, **options
            )
            self.assertFalse(runner.bounded_review(packet)["success"], options)
        self.assertNotEqual(
            self.cli("bounded", "--bounded-scope", scope_path, "--ignore-rules").returncode, 0
        )

    def test_bounded_python_rejects_tool_call_and_changed_file(self):
        packet = build_bounded_packet(str(self.repo), self.scope)
        events = self.root / "tool.jsonl"
        events.write_text('{"type":"item.started","item":{"type":"command_execution","id":"x"}}\n')
        reviewer = CodexReviewer(cwd=str(self.repo), codex_bin=str(self.binary))
        with mock.patch.dict(os.environ, {"FAKE_CODEX_JSONL_FILE": str(events)}):
            data = reviewer.bounded_review(packet)
        self.assertEqual(data["execution_status"], "policy_violation")
        (self.repo / "rewards.py").write_text("different\n")
        self.assertFalse(reviewer.bounded_review(packet)["success"])

    def test_missing_evidence_cannot_pass(self):
        scope_path = self.root / "scope.json"
        scope_path.write_text(json.dumps(self.scope))
        evidence = self.root / "evidence.json"
        for status, required, expected in [
            ("not_run", True, 1),
            ("failed", True, 1),
            ("not_run", False, 0),
        ]:
            check = {"name": "checkout", "status": status, "required": required}
            evidence.write_text(json.dumps({"version": 1, "checks": [check]}))
            result = self.cli(
                "bounded",
                "--bounded-scope",
                scope_path,
                "--evidence-json",
                evidence,
                "--enforce-gate",
                payload=CLEAN,
            )
            self.assertEqual(result.returncode, expected, result.stderr)
        self.assertEqual(
            derive_bundled_gate(dict(CLEAN, evidence_gaps=["缺少規格"]))[1], "inconclusive"
        )
        result = self.cli(
            "review",
            "--enforce-gate",
            payload=dict(CLEAN, overall_correctness="inconclusive", evidence_gaps=["缺少規格"]),
        )
        self.assertEqual(result.returncode, 1)

    def test_only_the_final_phase_of_the_latest_turn_counts(self):
        def message(phase):
            return {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "OK", "phase": phase},
            }

        done = {"type": "turn.completed"}
        for phase in ("commentary", "partial_answer", "unknown"):
            self.assertIsNone(extract_final([message(phase), done]))
        self.assertIsNone(
            extract_final([message("final_answer"), done, {"type": "turn.started"}, done])
        )
        self.assertEqual(extract_final([message("final_answer"), done]), "OK")
        self.assertEqual(extract_final([message(None), done]), "OK")
        self.assertIsNone(extract_final([message("commentary"), message(None), done]))
        events = self.root / "partial.jsonl"
        events.write_text(json.dumps(message("commentary")) + "\n" + json.dumps(done) + "\n")
        proc = self.cli(
            "review",
            "--enforce-gate",
            "--last-message-output",
            self.root / "last",
            payload=CLEAN,
            FAKE_CODEX_JSONL_FILE=str(events),
        )
        self.assertEqual(proc.returncode, 1)

    def test_findings_require_actual_file_and_valid_lines(self):
        item = self.payload["findings"][0]
        for path, line in [
            (self.root / "outside", 1),
            (self.repo / "app.py", 1),
            (self.repo / "rewards.py", 99),
        ]:
            item["code_location"] = {
                "absolute_file_path": str(path),
                "line_range": {"start": line, "end": line},
            }
            proc = self.cli("review", "--enforce-gate")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("Invalid finding location", proc.stderr)
        scope_path = self.root / "scope.json"
        scope_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "kind": "commit_snapshot",
                    "commit": "HEAD",
                    "files": [{"path": "app.py", "ranges": [{"start": 1, "end": 1}]}],
                }
            )
        )
        item["code_location"] = {
            "absolute_file_path": str(self.repo / "app.py"),
            "line_range": {"start": 2, "end": 2},
        }
        proc = self.cli(
            "bounded", "--bounded-scope", scope_path, payload=dict(self.payload, findings=[item])
        )
        self.assertEqual(proc.returncode, 1)

    def test_report_is_inert_numbered_and_only_shows_verified_source_on_request(self):
        self.payload["findings"].reverse()
        self.payload["findings"][0]["body"] = "</script><img src=x>**bold**"
        data = self.inspect()
        view = presentation(data)
        self.assertEqual([x["index"] for x in view["items"]], [2, 1, 0])
        self.assertIn("R1（P1 重要） 會員", markdown(view))
        html = html_report(view)
        self.assertNotIn("</script><img", html)
        self.assertNotIn(str(self.repo), html)
        self.assertNotIn("credit()", html)
        out = self.root / "report.html"
        proc = self.cli(
            "report", "--previous", self.receipt, "--include-source", "--report-html", out
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("credit()", out.read_text(encoding="utf-8"))
        original = self.receipt.read_bytes()
        self.assertEqual(
            self.cli(
                "report", "--previous", self.receipt, "--ui-fragment", self.receipt
            ).returncode,
            1,
        )
        self.assertEqual(original, self.receipt.read_bytes())
        self.assertEqual(len([c for c in read_fake_log(self.log) if "exec" in c["argv"]]), 1)

    def test_locate_refuses_drift_and_recheck_only_sends_selected_items(self):
        data = self.inspect()
        self.assertEqual(locate(data, "1,3", str(self.repo))[0]["line"], 2)
        self.assertEqual([i["ref"] for i in locate(data, "R3, 1,r3", str(self.repo))],
                         ["R3（P3 小問題）", "R1（P1 重要）"])
        with self.assertRaisesRegex(ValueError, "優先等級"):
            locate(data, "P1", str(self.repo))
        with self.assertRaises(ValueError):
            locate(data, "2", str(self.root))
        with self.assertRaises(ValueError):
            recheck_scope(data, "1", str(self.repo))
        (self.repo / "rewards.py").write_text("def issue():\n    credit_once()\n")
        self.assertNotEqual(
            self.cli("locate", "--previous", self.receipt, "--select", "1").returncode, 0
        )
        self.assertEqual(
            self.cli("locate", "--previous", self.receipt, "--select", "3").returncode, 0
        )
        self.assertNotEqual(
            self.cli("recheck", "--previous", self.receipt, "--select", "4").returncode, 0
        )
        new_receipt = self.root / "after.json"
        follow = self.cli(
            "recheck",
            "--previous",
            self.receipt,
            "--select",
            "1",
            "--result-json",
            new_receipt,
            payload=dict(CLEAN, recheck_results=[
                dict(id="R1", status="resolved", reason="已改成只發一次", finding=0),
            ]),
        )
        self.assertEqual(follow.returncode, 0, follow.stderr)
        checked = json.loads(new_receipt.read_text(encoding="utf-8"))
        self.assertEqual(checked["gate_status"], "not_evaluated")
        self.assertIn("局部", presentation(checked)["status"])
        self.assertIn("R1（P1 重要）", presentation(checked)["cheer"])
        packet = json.loads(read_fake_log(self.log)[-1]["stdin"])
        self.assertEqual(packet["scope"]["files"], ["rewards.py"])
        self.assertEqual(packet["scope"]["recheck"]["ids"], ["R1"])
        self.assertEqual(packet["previous_findings"]["items"][0]["id"], "R1")
        self.assertNotIn("訂單已取消", json.dumps(packet, ensure_ascii=False))
        self.assertEqual(data, json.loads(self.receipt.read_text(encoding="utf-8")))

    def test_empty_report_has_no_artificial_finding(self):
        data = self.inspect(payload=CLEAN)
        self.assertEqual(presentation(data)["items"], [])
        self.assertEqual(data["gate_status"], "passed")

    def test_empty_inputs_and_conflicting_scopes_never_launch(self):
        for option in ("--commit", "--base", "--bounded-scope"):
            self.assertEqual(self.cli("review", option, "", "--enforce-gate").returncode, 1)
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps({"version": 1, "scopes": [
            {"repo": str(self.repo), "kind": "uncommitted"}
        ]}))
        self.assertEqual(self.cli("diff", "HEAD", "--scope-manifest", manifest).returncode, 1)
        reviewer = CodexReviewer(cwd=str(self.repo), codex_bin=str(self.binary),
                                 scope_manifest=str(manifest), review_range="main..HEAD")
        self.assertFalse(reviewer.diff_review()["success"])
        with mock.patch.dict(os.environ, self.env):
            self.assertFalse(reviewer.run_review("check")["success"])
        self.assertFalse(any("exec" in row["argv"] for row in read_fake_log(self.log)))

    def test_full_review_binds_changed_file_set_and_head(self):
        target = self.repo / "rewards.py"
        git(self.repo, "add", target.name)

        def simulate(*args, **kwargs):
            change()
            return dict(success=True, execution_status="completed", terminal_event="turn.completed",
                        scope=kwargs["scope"], final_result=json.dumps(CLEAN))

        reviewer = CodexReviewer(cwd=str(self.repo), codex_bin=str(self.binary))
        for change in (lambda: (self.repo / "extra").write_text("new"),
                       lambda: git(self.repo, "commit", "-m", "move head")):
            with mock.patch("codex_reviewer.reviewer.CodexProcessRunner.run", simulate):
                result = reviewer.structured_review(uncommitted=True)
            self.assertEqual(result["gate_status"], "inconclusive")
            self.assertFalse(result["success"])

    def test_packet_detects_changes_between_capture_and_digest(self):
        original = _GitPacketBuilder._uncommitted_diff

        def capture(builder, scope):
            data = original(builder, scope)
            (self.repo / "rewards.py").write_text("new version")
            return data

        with mock.patch.object(_GitPacketBuilder, "_uncommitted_diff", capture):
            with self.assertRaisesRegex(BoundedScopeError, "變動"):
                build_bounded_packet(str(self.repo), self.scope)

    def test_failed_required_check_survives_legacy_packets_and_plain_output(self):
        evidence = dict(version=1, checks=[dict(name="retry-check", status="failed")])
        packet = build_bounded_packet(str(self.repo), self.scope, evidence=evidence)
        legacy = BoundedPacket(packet.prompt, packet.repository, packet.scope, packet.metrics,
                               packet.scope_fingerprint, packet.packet_sha256, packet.prompt_sha256)
        reviewer = CodexReviewer(cwd=str(self.repo), codex_bin=str(self.binary))
        with mock.patch.dict(os.environ, {"FAKE_CODEX_FINAL": json.dumps(CLEAN), **self.env}):
            for current in (packet, legacy):
                result = reviewer.bounded_review(current)
                self.assertEqual(result["gate_status"], "inconclusive")
                self.assertIn("retry-check", result["evidence_gaps"][0])
            for bad in (replace(packet, prompt=packet.prompt + " "),
                        replace(packet, scope=dict(packet.scope, files=["other"]))):
                self.assertFalse(reviewer.bounded_review(bad)["success"])
        scope_file, evidence_file = self.root / "scope.json", self.root / "evidence.json"
        scope_file.write_text(json.dumps(self.scope))
        evidence_file.write_text(json.dumps(evidence))
        proc = self.cli("bounded", "--bounded-scope", scope_file, "--evidence-json", evidence_file,
                        "--enforce-gate", payload=CLEAN)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout), CLEAN)
        self.assertIn("retry-check", proc.stderr)
        self.assertIn("inconclusive", proc.stderr)

    def test_export_never_clobbers_sources_or_other_outputs(self):
        self.inspect()
        target = self.repo / "rewards.py"
        original = target.read_bytes()
        alias, other = self.root / "alias", self.root / "other"
        alias.hardlink_to(target)
        for path in (target, alias):
            for args in (("report", "--previous", self.receipt, "--report-html", other,
                          "--ui-fragment", path, "--include-source"),
                         ("review", "--output", other, "--report-html", path),
                         ("review", "--result-json", path, "--ui-fragment", other)):
                proc = self.cli(*args)
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertFalse(other.exists())
                self.assertEqual(target.read_bytes(), original)
        self.assertEqual(len([row for row in read_fake_log(self.log) if "exec" in row["argv"]]), 1)

    def test_staged_and_unstaged_lines_are_bound_to_final_coordinates(self):
        target = self.repo / "app.py"
        lines = [f"line {i}\n" for i in range(1, 601)]
        target.write_text("".join(lines))
        git(self.repo, "add", "app.py")
        git(self.repo, "commit", "-m", "base")
        lines[249] = "staged\n"
        target.write_text("".join(lines))
        git(self.repo, "add", "app.py")
        lines[550] = "later\n"
        for shift in (0, 4, -4):
            current = ["extra\n"] * shift + lines[max(0, -shift):]
            target.write_text("".join(current))
            packet = build_bounded_packet(str(self.repo), dict(self.scope, files=["app.py"]))
            for n in (250 + shift, 551 + shift, 170 + shift, 330 + shift, 390, 169 + shift):
                finding = dict(code_location=dict(absolute_file_path=str(target),
                                                  line_range=dict(start=n, end=n)))
                errors = {}
                validate_locations(dict(packet.scope, repository=str(self.repo)), [finding],
                                   packet, errors=errors)
                self.assertEqual(bool(errors), n in (390, 169 + shift), (shift, n, errors))

    def test_deletion_tracks_absence_and_cites_real_preimage(self):
        target = self.repo / "app.py"
        original = target.read_bytes()
        parent = git(self.repo, "rev-parse", "HEAD").stdout.strip()
        target.unlink()
        self.payload["findings"] = self.payload["findings"][:1]
        self.payload["findings"][0]["code_location"]["absolute_file_path"] = str(target)
        prior = self.inspect()
        with self.assertRaises(ValueError):
            recheck_scope(prior, "1", str(self.repo))
        git(self.repo, "add", "app.py")
        git(self.repo, "commit", "-m", "delete")
        prior = self.inspect("--commit", "HEAD")
        self.assertEqual(prior["locations"][0]["revision"], parent)
        self.assertIn("刪除前 " + parent[:8], markdown(presentation(prior)))
        target.write_bytes(original)
        scope, _ = recheck_scope(prior, "1", str(self.repo))
        self.assertEqual(scope["files"], ["app.py"])
        with self.assertRaises(ValueError):
            locate(prior, "1", str(self.repo))

    def test_recheck_tracks_original_ids_new_findings_and_omissions(self):
        self.inspect()
        for name in ("receipt.py", "rewards.py"):
            (self.repo / name).write_text("first\nsecond\n")
        done = dict(id="R1", status="resolved", reason="已修正", finding=0)
        pending = dict(id="R3", status="unresolved", finding=1, reason="仍需調整")
        path = self.root / "checked.json"

        def follow(payload):
            proc = self.cli("recheck", "--previous", self.receipt, "--select", "R1,R3",
                            "--result-json", path, payload=payload)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(path.read_text())

        data = follow(dict(self.payload, findings=self.payload["findings"][2:],
                           recheck_results=[done, pending]))
        self.assertEqual([i["id"] for i in presentation(data)["items"]], ["R3"])
        self.assertIn("R1（P1 重要） · 已驗證修正", markdown(presentation(data)))
        self.assertIn("R3（P3 小問題） · 仍有問題 仍需調整", markdown(presentation(data)))
        raised = deepcopy(data)
        raised["structured_result"]["findings"][0].update(priority=0, title="[P0] 回饋尚未入帳")
        self.assertIn("R3（P0 立即處理） · 仍有問題（原為 P3）", markdown(presentation(raised)))
        legacy = deepcopy(data)
        del legacy["scope"]["recheck"]["priorities"]
        self.assertIn("R1（原等級未記錄）", markdown(presentation(legacy)))
        self.assertIn("R3（P3 小問題） · 仍有問題（原等級未記錄）", markdown(presentation(legacy)))
        legacy["scope"]["recheck"]["priorities"] = {"R1": True}
        with self.assertRaisesRegex(ValueError, "優先等級無效"):
            presentation(legacy)
        self.assertEqual(locate(data, "3", str(self.repo))[0]["id"], "R3")
        with self.assertRaises(ValueError):
            locate(data, "1", str(self.repo))
        changed = follow(dict(self.payload, findings=self.payload["findings"][::-1],
                              recheck_results=[done, pending]))
        self.assertEqual({i["id"] for i in presentation(changed)["items"]}, {"R3", "R4", "R5"})
        for rows in ([done], [done, done], []):
            missing = follow(dict(CLEAN, recheck_results=rows))
            self.assertEqual(missing["gate_status"], "inconclusive")
            self.assertFalse(presentation(missing)["cheer"])
            self.assertIn("R3（P3 小問題） · 需要證據", markdown(presentation(missing)))
        fixed = follow(dict(CLEAN, recheck_results=[done, dict(done, id="R3")]))
        self.assertEqual(fixed["gate_status"], "not_evaluated")
        self.assertEqual(len(presentation(fixed)["outcomes"]), 2)
        self.assertTrue(presentation(fixed)["cheer"])

    def test_snapshot_without_findings_still_identifies_file_and_lines(self):
        scope = self.root / "scope.json"
        scope.write_text(json.dumps(dict(version=1, kind="commit_snapshot", commit="HEAD",
                                         files=[dict(path="app.py", ranges=[dict(start=1, end=1)])])))
        proc = self.cli("bounded", "--bounded-scope", scope, "--markdown", payload=CLEAN)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("限定行數", proc.stdout)
        self.assertIn("app.py 第 1–1 行", proc.stdout)

    def test_blank_legacy_answer_cannot_promote_progress(self):
        progress = dict(type="agent_message", text="進行中")
        self.assertIsNone(extract_final([progress, dict(progress, text=" "), dict(type="turn.completed")]))

    @unittest.skipIf(sys.platform == "win32", "requires symlink support")
    def test_tracked_link_evidence_never_reads_target(self):
        link = self.repo / "config"
        link.symlink_to("old")
        git(self.repo, "add", link.name)
        git(self.repo, "commit", "-m", "add link")
        link.unlink()
        (self.root / "new").write_text("private bytes")
        link.symlink_to("../new")
        item = self.payload["findings"][1]
        item["code_location"]["absolute_file_path"] = str(link)
        report = self.root / "out.html"
        prior = self.inspect("--include-source", "--report-html", report)
        self.assertIn("../new", report.read_text())
        self.assertNotIn("private bytes", report.read_text())
        with self.assertRaises(ValueError):
            locate(prior, "2", str(self.repo))

    def test_bad_finding_keeps_other_evidence_but_never_passes(self):
        self.assertIsNone(bundled_error(self.payload))
        for bad in ("wrong-path", "bad-prefix"):
            payload = deepcopy(self.payload)
            item = payload["findings"][1]
            if bad == "wrong-path":
                item["code_location"]["absolute_file_path"] = str(self.repo / "missing")
            else:
                item["title"] = item["title"][4:]
                self.assertIsNotNone(bundled_error(payload))
            html = self.root / "partial.html"
            proc = self.cli("review", "--markdown", "--enforce-gate", "--include-source",
                            "--result-json", self.receipt, "--ui-fragment", html, payload=payload)
            self.assertEqual(proc.returncode, 1)
            data = json.loads(self.receipt.read_text())
            self.assertFalse(data["success"])
            self.assertEqual(data["gate_status"], "inconclusive")
            self.assertEqual(data["structured_result"], payload)
            self.assertEqual(set(data["invalid_findings"]), {"1"})
            self.assertFalse(presentation(data)["cheer"])
            self.assertIn("不能放行", html.read_text())
            self.assertIn("原始回覆第 2 項", proc.stdout)
            self.assertNotIn("訂單已取消", proc.stdout)
            self.assertEqual([x["id"] for x in locate(data, "1,3", str(self.repo))], ["R1", "R3"])
            with self.assertRaises(ValueError):
                recheck_scope(data, "2", str(self.repo))
            offline = self.cli("report", "--previous", self.receipt)
            self.assertEqual(offline.returncode, 1)
            self.assertIn("R3（P3 小問題） 回饋", offline.stdout)

    def test_recheck_failure_cannot_overwrite_inputs(self):
        self.inspect()
        target = self.repo / "rewards.py"
        alias = self.root / "copy"
        alias.hardlink_to(target)
        original = target.read_bytes()
        for output in (target, alias):
            proc = self.cli("recheck", "--previous", self.receipt, "--select", "1",
                            "--result-json", output)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(target.read_bytes(), original)
        receipt = self.root / "should-not-exist"
        proc = self.cli("recheck", "--previous", self.receipt, "--select", "1",
                        "--report-html", alias, "--result-json", receipt)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(receipt.exists())
        proc = self.cli("recheck", "--previous", self.root / "missing", "--select", "1",
                        "--result-json", alias)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(target.read_bytes(), original)

    def test_delayed_outputs_do_not_enter_scope_or_mask_concurrent_edits(self):
        raw, answer = self.repo / "events.jsonl", self.repo / "answer.json"
        proc = self.cli("review", "--enforce-gate", "--output", raw,
                        "--last-message-output", answer, payload=CLEAN)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("turn.completed", raw.read_text())
        self.assertEqual(json.loads(answer.read_text()), CLEAN)
        target = self.repo / "concurrent.json"

        def concurrent(runner, *args, **kwargs):
            Path(runner.output_file).write_text("private log")
            target.write_text("concurrent change")
            return dict(success=True, execution_status="completed", terminal_event="turn.completed",
                        scope=kwargs["scope"], final_result=json.dumps(CLEAN))

        reviewer = CodexReviewer(cwd=str(self.repo), codex_bin=str(self.binary), output_file=str(target))
        with mock.patch("codex_reviewer.reviewer.CodexProcessRunner.run", concurrent):
            data = reviewer.structured_review(uncommitted=True)
        self.assertEqual(data["gate_status"], "inconclusive")
        self.assertFalse(data["success"])
        self.assertEqual(target.read_text(), "concurrent change")

    def test_deleted_worktree_file_uses_index_in_both_modes(self):
        target = self.repo / "app.py"
        target.write_text("line one\nline two\nonly in index\n")
        git(self.repo, "add", "app.py")
        target.unlink()
        self.payload["findings"] = self.payload["findings"][:1]
        self.payload["findings"][0]["code_location"] = dict(
            absolute_file_path=str(target), line_range=dict(start=3, end=3))
        scope = self.root / "scope.json"
        scope.write_text(json.dumps(dict(self.scope, files=["app.py"])))
        for mode in (("review",), ("bounded", "--bounded-scope", scope)):
            html = self.root / "deleted.html"
            proc = self.cli(*mode, "--include-source", "--report-html", html)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("3  only in index", html.read_text())
            self.assertIn("刪除前暫存內容", html.read_text())

    def test_unmatched_recheck_finding_does_not_claim_a_new_bug(self):
        self.inspect()
        for name in ("rewards.py", "receipt.py"):
            (self.repo / name).write_text("changed\nchanged\n")
        payload = dict(self.payload, findings=self.payload["findings"][2:],
                       recheck_results=[dict(id="R1", status="resolved", finding=0, reason="已修正")])
        proc = self.cli("recheck", "--previous", self.receipt, "--select", "1,3",
                        "--markdown", payload=payload)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("R3（P3 小問題） 需要證據", proc.stdout)
        self.assertIn("待核對原編號", proc.stdout)
        self.assertNotIn("新增問題", proc.stdout)

    def test_submodule_checkout_is_bound_during_capture_and_execution(self):
        sub = init_git_fixture(self.repo / "child")
        git(self.repo, "add", "child")
        git(self.repo, "commit", "-m", "gitlink")
        scope = dict(self.scope, files=["child"])
        inspector = GitInspector(str(self.repo))

        def advance():
            git(sub, "commit", "--allow-empty", "-m", "change nested HEAD")

        advance()
        paths = inspector.metrics(ReviewScope("uncommitted")).paths
        self.assertIn("child", paths)
        first = inspector.workspace_digest(paths)
        advance()
        self.assertEqual(paths, inspector.metrics(ReviewScope("uncommitted")).paths)
        self.assertNotEqual(first, inspector.workspace_digest(paths))
        original = _GitPacketBuilder._uncommitted_diff

        def capture(builder, raw_scope):
            result = original(builder, raw_scope)
            advance()
            return result

        with mock.patch.object(_GitPacketBuilder, "_uncommitted_diff", capture):
            with self.assertRaisesRegex(BoundedScopeError, "變動"):
                build_bounded_packet(str(self.repo), scope)

        def run(*args, **kwargs):
            advance()
            return dict(success=True, execution_status="completed", terminal_event="turn.completed",
                        scope=kwargs["scope"], final_result=json.dumps(CLEAN))

        reviewer = CodexReviewer(cwd=str(self.repo), codex_bin=str(self.binary))
        with mock.patch("codex_reviewer.reviewer.CodexProcessRunner.run", run):
            self.assertEqual(reviewer.structured_review(uncommitted=True)["gate_status"], "inconclusive")
            packet = build_bounded_packet(str(self.repo), scope)
            self.assertEqual(reviewer.bounded_review(packet)["gate_status"], "inconclusive")

    def test_repo_tmpdir_never_enters_the_review(self):
        temp = self.repo / "tmp"
        temp.mkdir()
        env = {name: str(temp) for name in ("TMPDIR", "TEMP", "TMP")}
        for option in (None, "--output", "--last-message-output"):
            with self.subTest(output=option):
                path = self.repo / "log.txt"
                args = [option, path] if option else []
                proc = self.cli("review", "--enforce-gate", "--result-json", self.receipt,
                                *args, payload=CLEAN, **env)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads(self.receipt.read_text())["gate_status"], "passed")
                self.assertEqual(list(temp.iterdir()), [])
                if option:
                    self.assertIn("turn.completed" if option == "--output" else "overall_correctness",
                                  path.read_text())
                    path.unlink()

        def concurrent(runner, *args, **kwargs):
            log = Path(runner.output_file)
            self.assertFalse(log.resolve().is_relative_to(self.repo))
            log.write_text("log")
            (temp / "user.txt").write_text("other change")
            return dict(success=True, execution_status="completed", terminal_event="turn.completed",
                        scope=kwargs["scope"], final_result=json.dumps(CLEAN))

        reviewer = CodexReviewer(cwd=str(self.repo), codex_bin=str(self.binary), output_file=str(path))
        with mock.patch.object(tempfile, "tempdir", str(temp)), \
                mock.patch("codex_reviewer.reviewer.CodexProcessRunner.run", concurrent):
            result = reviewer.structured_review(uncommitted=True)
        self.assertEqual(result["gate_status"], "inconclusive")
        self.assertIn("變更清單", result["error"])
        self.assertEqual((temp / "user.txt").read_text(), "other change")

    def test_recheck_deleted_path_compares_staged_content(self):
        target = self.repo / "app.py"
        self.payload["findings"] = self.payload["findings"][:1]
        self.payload["findings"][0]["code_location"] = dict(
            absolute_file_path=str(target), line_range=dict(start=3, end=3))

        def stage_then_delete(value):
            target.write_text("first\nsecond\n" + value + "\n")
            git(self.repo, "add", target.name)
            target.unlink()

        stage_then_delete("old value")
        prior = self.inspect()
        self.assertTrue(prior["locations"][0]["deleted"])
        args = ["recheck", "--previous", self.receipt, "--select", "1"]
        stage_then_delete("old value")
        denied = self.cli(*args, "--dry-run")
        self.assertEqual(denied.returncode, 1)
        self.assertIn("仍是原版本", denied.stderr)
        stage_then_delete("corrected value")
        done = dict(id="R1", status="resolved", reason="暫存內容已更新", finding=0)
        checked = self.cli(*args, payload=dict(CLEAN, recheck_results=[done]))
        self.assertEqual(checked.returncode, 0, checked.stderr)
        packet = json.loads(read_fake_log(self.log)[-1]["stdin"])
        self.assertEqual(packet["scope"]["recheck"]["ids"], ["R1"])
        record, = packet["files"]
        self.assertIn("+corrected value", record["staged_patch"])
        self.assertIn("-corrected value", record["unstaged_patch"])
        self.assertNotIn("old value", str(record))
        self.assertFalse(target.exists())

    @unittest.skipIf(os.name == "nt", "Windows filenames cannot contain a colon")
    def test_stage_like_names_keep_their_own_deleted_source(self):
        paths = [self.repo / f"{n}:notes" for n in range(4)]
        (self.repo / "notes").write_text("OTHER FILE\n")
        findings = []
        for n, path in enumerate(paths):
            path.write_text(f"original {n}\n")
            findings.append(dict(self.payload["findings"][0], code_location=dict(
                absolute_file_path=str(path), line_range=dict(start=1, end=1))))
        git(self.repo, "add", "--", "notes", *(path.name for path in paths))
        expected = ["blob:" + git(self.repo, "hash-object", "--", p.name).stdout.strip() for p in paths]
        for path in paths:
            path.unlink()
        scope = self.root / "scope.json"
        scope.write_text(json.dumps(dict(self.scope, files=[p.name for p in paths])))
        for mode in (("review",), ("bounded", "--bounded-scope", scope)):
            html = self.root / "special.html"
            proc = self.cli(*mode, "--result-json", self.receipt, "--include-source", "--report-html",
                            html, payload=dict(self.payload, findings=findings))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(self.receipt.read_text())
            self.assertEqual([loc["revision"] for loc in data["locations"]], expected)
            self.assertNotIn("OTHER FILE", html.read_text())
            for n in range(4):
                self.assertIn(f"1  original {n}", html.read_text())
            with self.assertRaisesRegex(ValueError, "仍是原版本"):
                recheck_scope(data, "1", str(self.repo))

    def test_clean_review_cheer_is_grounded_and_stable_across_reports(self):
        benefit = "同一筆通知重送，會員也只領到一次回饋"
        payload = dict(CLEAN, overall_explanation=f"已核對回饋流程。\n亮點｜{benefit}。")
        html = self.root / "clean.html"
        proc = self.cli("review", "--markdown", "--result-json", self.receipt,
                        "--report-html", html, payload=payload)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(self.receipt.read_text())
        self.assertEqual(data["structured_result"], payload)
        view = presentation(data)
        self.assertEqual(view["summary"], "已核對回饋流程。")
        self.assertTrue(view["cheer"].startswith(benefit + "。"))
        self.assertGreater(len(view["cheer"]), len(benefit) + 1)
        self.assertIn(view["cheer"], html.read_text())
        self.assertIn(view["cheer"], proc.stdout)
        self.assertEqual(proc.stdout.count(benefit), 1)
        fragment = self.root / "clean-fragment.html"
        replay = self.cli("report", "--previous", self.receipt, "--ui-fragment", fragment)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertEqual(replay.stdout, proc.stdout)
        self.assertIn(view["cheer"], fragment.read_text())
        self.assertEqual(len([c for c in read_fake_log(self.log) if "exec" in c["argv"]]), 1)
        variants = {presentation(dict(data, structured_result=dict(payload,
                    overall_explanation=f"核對第 {i} 批。\n亮點｜{benefit}。")))["cheer"]
                    for i in range(24)}
        self.assertGreater(len(variants), 1)

    def test_cheer_stays_off_for_warnings_quick_and_missing_evidence(self):
        payload = dict(CLEAN, overall_explanation="已檢查。\n亮點｜只發一次回饋。")
        data = self.inspect(payload=payload)
        for changes in (dict(gate_status="not_evaluated"), dict(review_verdict="inconclusive"),
                        dict(policy_violation={"type": "tool"}), dict(evidence_gaps=["沒跑必要測試"]),
                        dict(structured_result=dict(payload, evidence_gaps=["缺證據"]))):
            with self.subTest(changes=changes):
                view = presentation(dict(data, **changes))
                self.assertFalse(view["cheer"])
                self.assertNotIn("只發一次回饋", markdown(view))
        warning = dict(self.payload["findings"][0], priority=3, title="[P3] 有待修的小問題")
        result = self.inspect(payload=dict(payload, findings=[warning]))
        self.assertEqual(result["gate_status"], "passed_with_warnings")
        self.assertFalse(presentation(result)["cheer"])
        quick = self.inspect("--quick", payload=payload)
        self.assertFalse(presentation(quick)["cheer"])
        self.assertFalse(presentation(self.inspect(payload=CLEAN))["cheer"])
