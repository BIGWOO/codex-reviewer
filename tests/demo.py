"""Generate a reproducible offline example with the real CLI and a fake response."""

import argparse
import json
from pathlib import Path
import tempfile

from tests.helpers import init_git_fixture, make_fake_codex, run_cli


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


def make_demo(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        repo = init_git_fixture(root / "shop")
        (repo / "rewards.py").write_text(
            "def on_payment(wallet, order):\n    wallet.credit(order.reward)\n", encoding="utf-8"
        )
        (repo / "receipt.py").write_text(
            'def receipt(order):\n    return "已入帳"\n', encoding="utf-8"
        )
        cli = ("--codex-bin", str(make_fake_codex(root)), "--cd", str(repo))
        previous = root / "review.json"
        result = run_cli(
            "review", *cli,
            "--result-json", previous,
            "--include-source",
            "--markdown",
            "--report-html",
            str(directory / "demo.html"),
            "--ui-fragment",
            str(directory / "demo-inline.html"),
            env={"FAKE_CODEX_FINAL": json.dumps(example_result(repo))},
        )
        if result.returncode:
            raise RuntimeError(result.stderr)
        print(result.stdout)

        # Keep the unselected cancellation issue in this simulated follow-up.
        (repo / "rewards.py").write_text(
            "def on_payment(wallet, order):\n    wallet.credit_once(order.id, order.reward)\n",
            encoding="utf-8",
        )
        (repo / "receipt.py").write_text(
            'def receipt(order):\n    return "已入帳" if order.credited else "處理中"\n',
            encoding="utf-8",
        )
        follow_up = {
            "overall_correctness": "patch is correct",
            "overall_confidence_score": 0.98,
            "overall_explanation": (
                "第 1、3 項已修正。第 2 項的取消訂單問題仍待處理。\n"
                "亮點｜同一筆通知來兩次，會員的 50 元回饋還是 50 元。"
            ),
            "findings": [],
            "evidence_gaps": [],
            "recheck_results": [
                dict(id="R1", status="resolved", finding=0, reason="同一筆訂單只會入帳一次。"),
                dict(id="R3", status="resolved", finding=0, reason="回饋到帳前，收據會顯示「處理中」。"),
            ],
        }
        result = run_cli(
            "recheck", *cli, "--previous", previous, "--select", "1,3",
            "--report-html", directory / "recheck.html",
            env={"FAKE_CODEX_FINAL": json.dumps(follow_up)},
        )
        if result.returncode:
            raise RuntimeError(result.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="離線產生購物回饋示範報告")
    parser.add_argument("directory", type=Path)
    make_demo(parser.parse_args().directory.resolve())
