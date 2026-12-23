"""One presentation model for the offline report, inline UI and follow-ups."""

from __future__ import annotations

import json
from pathlib import Path
import random
import re

from .catalog import DEFAULT_MODEL
from .locations import file_digest, index_blob, worktree_file
from .schema import PRIORITY_LABELS, bundled_error, finding_ref, recheck_outcomes
from .scope import GitInspector


TEMPLATE = Path(__file__).with_name("review.html")
GATES = {
    "blocked": "建議先修再合併",
    "inconclusive": "目前無法判定",
    "passed_with_warnings": "通過，有小問題",
    "passed": "審查通過",
    "not_evaluated": "未做正式判定",
}


def partial_report(result):
    return (result.get("success") is False and result.get("gate_status") == "inconclusive"
            and result.get("execution_status") == "completed"
            and result.get("terminal_event") == "turn.completed"
            and isinstance(result.get("invalid_findings"), dict) and bool(result["invalid_findings"]))


def _coverage(scope):
    names = {"commit_snapshot": "限定行數", "commit_diff": "限定提交差異",
             "uncommitted_diff": "限定工作區差異"}
    rows = []
    for file in scope.get("files", []):
        if isinstance(file, str):
            rows.append(file)
        else:
            spans = "、".join(f"{r['start']}–{r['end']}" for r in file["ranges"])
            rows.append(f"{file['path']} 第 {spans} 行")
    return names.get(scope["kind"]), rows


def _revision(loc):
    ref = loc["revision"]
    if ref == "worktree":
        return "符號連結文字" if loc.get("symlink") else "工作區"
    if ref.startswith("blob:"):
        return "刪除前暫存內容 " + ref[5:13]
    label = ref[:8] + ("^1" if ref.endswith("^1") else "")
    return "刪除前 " + label if loc.get("deleted") or ref.endswith("^1") else label


def _summary(result, key, outcomes, missing):
    payload = result["structured_result"]
    text = payload["overall_explanation"].strip()
    # The model supplies a fact. Only the local, validated result can add praise.
    summary, marker, benefit = text.rpartition("\n亮點｜")
    if not marker or not summary.strip() or not benefit.strip() or "\n" in benefit:
        summary, benefit = text, ""
    if partial_report(result) or missing:
        return "僅列出可核對的發現，請先補齊證據。", ""
    recheck = bool(result["scope"].get("recheck"))
    clean = (
        result["gate_status"] == ("not_evaluated" if recheck else "passed")
        and result.get("review_verdict") == "correct"
        and payload["overall_correctness"] == "patch is correct"
        and not (payload["findings"] or payload["evidence_gaps"] or result.get("evidence_gaps"))
        and not (result.get("policy_violation") or result.get("timed_out") or result.get("error"))
        and (not recheck or (outcomes and all(row["status"] == "resolved" for row in outcomes)))
    )
    if not clean:
        return summary.strip(), ""
    # Use the report identity so Markdown, offline HTML and the app agree on replay.
    rng = random.Random(key)
    if not benefit and outcomes:
        issue_id = rng.choice(outcomes)["id"]
        priorities = result["scope"]["recheck"].get("priorities", {})
        benefit = f"連 {finding_ref(issue_id, priorities.get(issue_id))} 這個細節也修好了"
    if not benefit:
        return summary.strip(), ""
    ending = rng.choice((
        "這個細節，值得幫你加一顆星 ⭐",
        "替未來的你跟今天的你說聲謝啦 XD",
        "這杯珍奶，算我精神上請的 🧋",
        "這種改動我喜歡，擊個掌 🙌",
    ))
    return summary.strip(), benefit.strip().rstrip("。") + "。" + ending


def presentation(result):
    """Number the most urgent file first. Keep the original JSON in source order."""
    payload = result.get("structured_result")
    partial = partial_report(result)
    errors = result.get("invalid_findings", {})
    malformed = {}
    recheck = (result.get("scope") or {}).get("recheck")
    if (
        (result.get("success") is not True and not partial)
        or (errors and not partial)
        or result.get("execution_status") != "completed"
        or result.get("terminal_event") != "turn.completed"
        or result.get("mode") not in {"bounded", "structured"}
        or result.get("model") != DEFAULT_MODEL
        or bundled_error(payload, recheck=bool(recheck), invalid=malformed)
    ):
        raise ValueError("需要完整且符合 v3 內建格式的審查結果")
    if not isinstance(result.get("locations"), list):
        raise ValueError("舊版或自訂報告缺少位置紀錄，請改用原始 JSON")
    scope = result["scope"]
    root = Path(scope["repository"])
    locations = result["locations"]
    if len(locations) != len(payload["findings"]):
        raise ValueError("問題數量與位置紀錄不一致")
    if (set(malformed) - set(errors)
            or set(errors) != {str(i) for i, loc in enumerate(locations) if loc is None}):
        raise ValueError("無法核對略過的項目")
    outcomes, missing = recheck_outcomes(scope, payload, locations)
    groups = {}
    verified = ((i, f) for i, f in enumerate(payload["findings"]) if str(i) not in errors)
    for index, finding in sorted(verified, key=lambda pair: pair[1]["priority"]):
        loc = locations[index]
        original = finding["code_location"]
        path = loc["path"]
        if (
            Path(path).is_absolute()
            or ".." in Path(path).parts
            or not path
            or root / path != Path(original["absolute_file_path"])
            or original["line_range"] != {"start": loc["start"], "end": loc["end"]}
            or not re.fullmatch(r"[0-9a-f]{64}", loc["sha256"])
        ):
            raise ValueError("審查位置與原始結果不一致")
        priority = finding["priority"]
        groups.setdefault(path, []).append(
            {
                "file": path,
                "line": loc["start"],
                "end": loc["end"],
                "index": index,
                "name": finding["title"][4:].strip(),
                "impact": finding["body"],
                "fix": finding["recommendation"],
                "check": finding["verification"],
                "example": finding["example"],
                "evidence": finding["evidence"],
                "level": PRIORITY_LABELS[priority],
                "priority": priority,
                "revision": _revision(loc),
            }
        )
    items = [item for group in groups.values() for item in group]
    original = {row["finding"]: row["id"] for row in outcomes if row["finding"]}
    highest = (recheck or {}).get("max_id", 0)
    for number, item in enumerate(items, 1):
        if recheck and item["index"] + 1 not in original:
            highest += 1
            item["id"] = f"R{highest}"
            prefix = "待核對原編號" if missing else "新增問題"
            item["name"] = f"{prefix} · {item['name']}"
        else:
            default = item["index"] + 1 if partial else number
            item["id"] = original.get(item["index"] + 1, f"R{default}")
    version = (
        scope.get("resolved_commit") or scope.get("resolved_head") or scope.get("resolved_value")
    )
    label = "工作區" if not version else version[:8]
    if scope.get("resolved_head"):
        label = f"{scope['resolved_value'][:8]}…{label}"
    kind, coverage = _coverage(scope)
    if kind:
        label = f"{kind} · {label}"
    identity = json.dumps([scope, payload, locations, result.get("packet_sha256")], sort_keys=True)
    key = file_digest(identity.encode())[:12]
    summary, cheer = _summary(result, key, outcomes, missing)
    metrics = scope.get("metrics", {})
    count = metrics.get("files", metrics.get("changed_files"))
    status = GATES[result["gate_status"]]
    if partial:
        status = "部分項目無法核實，不能放行"
    if recheck:
        if result["gate_status"] == "not_evaluated":
            status = "局部複查完成，仍有提醒" if items else "局部複查未發現問題"
        label += " · 局部複查"
        if missing:
            status = "複查仍缺證據，不能放行"
    labels = {"resolved": "已驗證修正", "unresolved": "仍有問題", "insufficient_evidence": "需要證據"}
    priorities = (recheck or {}).get("priorities", {})
    current = {item["id"]: item["priority"] for item in items}
    lines = []
    for row in outcomes:
        previous = priorities.get(row["id"])
        # Resolved items no longer have a current finding. Keep their previous priority.
        priority = current.get(row["id"], previous)
        ref = finding_ref(row["id"], priority)
        change = ""
        if previous != priority:
            change = "（原等級未記錄）" if previous is None else f"（原為 P{previous}）"
        lines.append(f"{ref} · {labels[row['status']]}{change}　{row['reason']}")
    return dict(
        key=key,
        items=items,
        coverage=coverage,
        outcomes=lines,
        summary=summary,
        cheer=cheer,
        scope=label,
        files=count,
        status=status,
        gaps=result.get("evidence_gaps", payload["evidence_gaps"]),
        model=result["model"],
        effort=result["effort"],
    )


def selected(result, selection, cwd):
    view = presentation(result)
    root = Path(GitInspector(cwd).root())
    if str(root) != result["scope"]["repository"]:
        raise ValueError("這份審查屬於不同的專案，請核對 --cd")
    keys = [token.strip().upper() for token in selection.split(",")]
    ids = [f"R{key}" if key.isdecimal() else key for key in keys]
    by_id = {item["id"]: item for item in view["items"]}
    if any(key not in by_id for key in ids):
        raise ValueError("請用報告的問題編號，例如 --select R1,R3。P 是優先等級。")
    return root, view["key"], [by_id[key] for key in dict.fromkeys(ids)]


def locate(result, selection, cwd):
    root, _, items = selected(result, selection, cwd)
    matches = []
    for item in items:
        path = item["file"]
        content = worktree_file(root, path)
        loc = result["locations"][item["index"]]
        if (root / path).is_symlink():
            raise ValueError(f"{path} 是符號連結，請查看報告的連結文字，不開啟目標")
        if loc.get("deleted") or content is None or file_digest(content) != loc["sha256"]:
            raise ValueError(f"{path} 與受審版本不同，請先比對差異，勿沿用舊行號")
        matches.append(
            dict(id=item["id"], priority=item["priority"], ref=finding_ref(item["id"], item["priority"]),
                 path=str(root / path), line=item["line"], end=item["end"])
        )
    return matches


def recheck_scope(result, selection, cwd):
    root, key, items = selected(result, selection, cwd)
    paths = list(dict.fromkeys(item["file"] for item in items))
    for item in items:
        content = worktree_file(root, item["file"])
        loc = result["locations"][item["index"]]
        if loc.get("deleted"):
            if content is not None:
                continue
            # A missing worktree path can still have a newly staged preimage.
            current = index_blob(GitInspector(str(root)), item["file"])
            ref = loc["revision"]
            previous = ref[5:] if ref.startswith("blob:") else None
            same = current == previous
        else:
            same = (content is not None and file_digest(content) == loc["sha256"]
                    and (root / item["file"]).is_symlink() == loc.get("symlink", False))
        if same:
            raise ValueError(f"{item['file']} 仍是原版本，請勿重複審查相同內容")
    focus = {
        "review_id": key,
        "max_id": max(len(result["locations"]), result["scope"].get("recheck", {}).get("max_id", 0),
                      *(int(item["id"][1:]) for item in presentation(result)["items"])),
        "items": [
            {field: item[field] for field in ("id", "priority", "file", "name", "impact", "check")}
            for item in items
        ],
    }
    return {"version": 1, "kind": "uncommitted_diff", "files": paths}, focus


def _plain(text):
    value = " ".join(text.split())
    return re.sub(r"([\\`*_{}\[\]()<>#!|~])", r"\\\1", value)


def markdown(view):
    rows = [
        f"**{view['status']}** · {view['scope']} · {len(view['items'])} 項發現 · `{view['key']}`",
        "",
        _plain(view["summary"]),
    ]
    if view.get("coverage"):
        rows.extend(["", "本次只審查　" + "、".join(_plain(f) for f in view["coverage"])])
    for outcome in view.get("outcomes", []):
        rows.extend(["", _plain(outcome)])
    for gap in view["gaps"]:
        rows.extend(["", f"**還缺的證據**　{_plain(gap)}"])
    if view.get("cheer"):
        rows.extend(["", "> " + _plain(view["cheer"])])
    last = None
    for item in view["items"]:
        if last != item["file"]:
            last = item["file"]
            rows.extend(["", f"### {_plain(last)}"])
        span = str(item["line"]) + (f"–{item['end']}" if item["line"] != item["end"] else "")
        rows.extend(
            [
                "",
                f"**{finding_ref(item['id'], item['priority'])} {_plain(item['name'])}**"
                f" · 第 {span} 行 · {_plain(item['revision'])}",
                "",
                _plain(item["impact"]),
                "",
                f"建議　{_plain(item['fix'])}",
                "",
                f"假設情境　{_plain(item['example'])}",
                "",
                f"證據　{_plain(item['evidence'])}",
                "",
                f"驗證方式　{_plain(item['check'])}",
            ]
        )
    return "\n".join(rows) + "\n"


def html_report(view, *, inline=False):
    # Treat all reviewer and repository text as inert JSON, including </script>.
    data = json.dumps(view, ensure_ascii=False, separators=(",", ":"))
    for token in ("<", ">", "&", "\u2028", "\u2029"):
        data = data.replace(token, f"\\u{ord(token):04x}")
    english = view.get("lang") == "en"
    lang = "en" if english else "zh-Hant"
    title = "Code review" if english else "程式碼審查"
    fragment = TEMPLATE.read_text(encoding="utf-8").replace("__INLINE__", str(inline).lower())
    fragment = fragment.replace("__LANG__", lang)
    fragment = fragment.replace("__REPORT_DATA__", data)
    if inline:
        if len(fragment.encode()) >= 1_000_000:
            raise ValueError("互動清單超過大小限制，請使用 Markdown 或獨立 HTML")
        return fragment
    return (
        f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Codex Reviewer · {title}</title>
<style>:root{{color-scheme:light dark}}body{{margin:0 auto;max-width:840px;background:light-dark(#f5f6f8,#161616)}}</style>
</head><body>"""
        + fragment
        + "</body></html>\n"
    )


def include_source(view, result, cwd):
    """Only expose verified, explicitly requested, cited lines (at most 12)."""
    root = Path(GitInspector(cwd).root())
    if str(root) != result["scope"]["repository"]:
        raise ValueError("程式碼須從原審查專案取得，請核對 --cd")
    git = GitInspector(str(root))
    for item in view["items"]:
        loc = result["locations"][item["index"]]
        ref, path = loc["revision"], item["file"]
        if ref == "worktree":
            content = worktree_file(root, path)
            if (root / path).is_symlink() != loc.get("symlink", False):
                raise ValueError(f"{path} 檔案類型已變動")
        elif re.fullmatch(r"blob:[a-f0-9]{40,64}", ref):
            blob = git._run(["cat-file", "blob", ref[5:]], text=False)
            content = blob.stdout if blob.returncode == 0 else None
        elif re.fullmatch(r"(?:[a-f0-9]{40,64}(?:\^1)?|HEAD)", ref):
            blob = git._run(["cat-file", "blob", f"{ref}:{path}"], text=False)
            content = blob.stdout if blob.returncode == 0 else None
        else:
            raise ValueError("無效的原始檔版本")
        if content is None or file_digest(content) != loc["sha256"]:
            raise ValueError(f"{path} 版本已變動，無法附上原始程式碼")
        lines = content.decode("utf-8").splitlines()
        start, end = loc["start"], loc["end"]
        if end > len(lines):
            raise ValueError("引用行已超出檔案範圍")
        excerpt = [
            f"{i}  {lines[i - 1][:240]}" + ("…" if len(lines[i - 1]) > 240 else "")
            for i in range(start, min(end + 1, start + 12))
        ]
        if end >= start + 12:
            excerpt.append("…")
        item["code"] = "\n".join(excerpt)
