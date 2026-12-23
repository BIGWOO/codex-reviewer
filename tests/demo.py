"""Build bilingual, offline coffee shop reports with the real CLI and simulated replies."""

import argparse
import json
from pathlib import Path
import tempfile

from scripts.codex_reviewer.report import html_report, include_source, presentation
from scripts.codex_reviewer.schema import PRIORITY_LABELS
from tests.helpers import init_git_fixture, make_fake_codex, run_cli


def coffee_review(repo, english):
    def finding(priority, path, line, *, en, zh):
        title, body, example, fix, check, evidence = en if english else zh
        return dict(
            priority=priority, title=f"[P{priority}] {title}", body=body, example=example,
            recommendation=fix, verification=check, evidence=evidence, confidence_score=0.95,
            code_location={
                "absolute_file_path": str(repo / path),
                "line_range": {"start": line, "end": line},
            },
        )

    return {
        "overall_correctness": "patch is incorrect",
        "overall_confidence_score": 0.95,
        "overall_explanation": (
            "Fix the subtotal first. The shop loses $5 each time someone orders two lattes."
            if english else "先修結帳金額。顧客每次點兩杯拿鐵，店家就少收 60 元。"
        ),
        "evidence_gaps": [],
        "findings": [
            finding(
                1, "cart.py", 2,
                en=(
                    "Checkout charges for one latte when you order two",
                    "Changing the quantity from one to two leaves the subtotal unchanged.",
                    "Two $5 lattes should cost $10. Checkout still shows $5.",
                    "Multiply the price per cup by the number of cups.",
                    "Order one, two, then three $5 lattes. Expect $5, $10, then $15.",
                    "The subtotal function returns the price of one cup. It never uses the quantity.",
                ),
                zh=(
                    "點了兩杯拿鐵，結帳卻只算一杯的錢",
                    "顧客把數量從一杯改成兩杯，購物車的小計卻沒有跟著變。",
                    "一杯拿鐵 60 元，兩杯應收 120 元，結帳畫面卻仍顯示 60 元。",
                    "用每杯單價乘上杯數，算出這筆小計。",
                    "依序點一杯、兩杯、三杯，確認小計是 60、120、180 元。",
                    "計算小計時直接回傳單價，沒有用到顧客選的杯數。",
                ),
            ),
            finding(
                2, "cart.py", 5,
                en=(
                    "Free delivery fails at exactly $25",
                    "The shop promises free delivery on orders of $25 or more.",
                    "A customer spends exactly $25 but still has to pay for delivery.",
                    "Include orders that meet the threshold exactly.",
                    "Check that $24 incurs a fee and $25 ships free.",
                    "The comparison uses > instead of >=.",
                ),
                zh=(
                    "訂單剛好滿 300 元，卻沒有免運",
                    "店家寫著滿 300 元免運，系統卻要求訂單超過 300 元。",
                    "訂單剛好 300 元，結帳時仍會加上運費。",
                    "金額大於或等於免運門檻時就免運。",
                    "確認 299 元要付運費，300 元免運。",
                    "判斷免運時只用大於，少了等於。",
                ),
            ),
            finding(
                2, "receipt.py", 2,
                en=(
                    "The receipt always shows one cup",
                    "The receipt shows the wrong quantity whenever someone orders more than one cup.",
                    "A customer orders two lattes. The receipt says “1”.",
                    "Show the number of cups in the order.",
                    "Order two lattes and check that the receipt shows two cups.",
                    "The receipt returns a fixed count of 1.",
                ),
                zh=(
                    "不管點幾杯，收據都只印一杯",
                    "顧客點了多杯飲料，拿到收據時會以為店家漏單。",
                    "點了兩杯拿鐵，收據上的數量卻是 1。",
                    "收據要印出訂單上的實際杯數。",
                    "點兩杯拿鐵，確認收據上的數量是 2。",
                    "收據的杯數固定寫成 1。",
                ),
            ),
        ],
    }


def coffee_recheck(english):
    summary, benefit, total, receipt = (
        ("Checkout and receipt quantities are fixed. The delivery fee issue is still open.",
         "Two $5 lattes now come to $10.", "Checkout charges $10 for two lattes.",
         "The receipt shows both cups.")
        if english else
        ("結帳金額和收據杯數都已修正。免運門檻這次沒改，仍待處理。",
         "兩杯拿鐵現在會收足 120 元。", "兩杯拿鐵結帳金額為 120 元。", "收據正確列出兩杯。")
    )
    return {
        "overall_correctness": "patch is correct",
        "overall_confidence_score": 0.98,
        "overall_explanation": f"{summary}\n亮點｜{benefit}",
        "findings": [], "evidence_gaps": [],
        "recheck_results": [
            dict(id="R1", status="resolved", finding=0, reason=total),
            dict(id="R3", status="resolved", finding=0, reason=receipt),
        ],
    }


def english_demo(result, repo, output):
    """Localize the sample only. Keep the CLI's normal report language unchanged."""
    view = presentation(result)
    levels = ("Critical", "Important", "Suggested fix", "Minor")
    view["lang"] = "en"
    view["scope"] = "Working tree"
    if result["scope"].get("recheck"):
        if not view["cheer"] or view["items"]:
            raise ValueError("Expected a clean sample recheck")
        view["scope"] += " · Selected findings"
        view["status"] = "Both fixes verified"
        view["outcomes"] = [line.replace("已驗證修正　", "Verified · ") for line in view["outcomes"]]
        for n, label in enumerate(PRIORITY_LABELS):
            view["outcomes"] = [line.replace(f"（P{n} {label}）", f" (P{n} {levels[n]})")
                                for line in view["outcomes"]]
        view["cheer"] = "Two $5 lattes now come to $10. That second cup is finally paying its way! ☕"
    else:
        include_source(view, result, str(repo))
        if result["gate_status"] != "blocked":
            raise ValueError("Expected a blocked sample review")
        view["status"] = "Fix before merging"
        for item in view["items"]:
            item["level"] = levels[item["priority"]]
            item["revision"] = "Working tree"
    output.write_text(html_report(view), encoding="utf-8")


def make_demo(directory, english=False):
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        repo = init_git_fixture(root / "coffee")
        cli = ("--codex-bin", str(make_fake_codex(root)), "--cd", str(repo))
        previous = root / "review.json"
        delivery = f"\ndef free_delivery(total):\n    return total > {25 if english else 300}\n"

        def write_sample(subtotal, count):
            (repo / "cart.py").write_text(
                f"def subtotal(price, cups):\n    return {subtotal}\n" + delivery, encoding="utf-8"
            )
            (repo / "receipt.py").write_text(
                f"def cups_on_receipt(cups):\n    return {count}\n", encoding="utf-8"
            )

        def render(mode, payload, filename, result_path, *options):
            output = directory / filename
            args = [] if english else ["--report-html", output]
            proc = run_cli(
                mode, *cli, "--result-json", result_path, *args, *options,
                env={"FAKE_CODEX_FINAL": json.dumps(payload)},
            )
            if proc.returncode:
                raise RuntimeError(proc.stderr)
            if english:
                english_demo(json.loads(result_path.read_text(encoding="utf-8")), repo, output)
            elif mode == "review":
                print(proc.stdout)

        write_sample("price", "1")
        options = [] if english else ["--include-source", "--markdown", "--ui-fragment",
                                      directory / "demo-inline.html"]
        render("review", coffee_review(repo, english), "demo.html", previous, *options)
        # Leave the unselected free-delivery threshold unchanged.
        write_sample("price * cups", "cups")
        options = [] if english else ["--ui-fragment", directory / "recheck-inline.html"]
        render("recheck", coffee_recheck(english), "recheck.html", root / "recheck.json",
               "--previous", previous, "--select", "R1,R3", *options)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="離線產生咖啡店的中英文審查與複查範例")
    parser.add_argument("directory", type=Path)
    target = parser.parse_args().directory.resolve()
    make_demo(target)
    make_demo(target / "en", english=True)
