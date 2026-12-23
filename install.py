#!/usr/bin/env python3
"""Install the Codex Reviewer release that shipped this standalone bootstrapper."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request

VERSION = "v3.0.1"
REPO = "https://github.com/BIGWOO/codex-reviewer.git"
NAME = "codex-reviewer"


class Stop(RuntimeError):
    """Show a specific recovery instruction without printing credentials."""


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, timeout=180,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"},
    )
    if result.returncode:
        raise Stop(f"git {args[0]} 失敗。請檢查 {root} 的 Git 狀態、權限與網路。")
    return result.stdout.decode("utf-8").strip()


def locate(home):
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    primary = home / ".agents" / "skills" / NAME
    paths = [primary, codex / "skills" / NAME, home / ".codex" / "skills" / NAME]
    custom = os.environ.get("CODEX_REVIEWER_SKILL_DIR")
    if custom:
        paths.append(Path(custom).expanduser())
    found = set()
    for path in dict.fromkeys(paths):
        if not path.is_absolute():
            raise Stop(f"技能位置必須是絕對路徑：{path}")
        if os.path.lexists(path):
            if not path.is_dir():
                raise Stop(f"無效連結或非目錄，請先確認：{path}")
            found.add(path.resolve(strict=True))
    if len(found) > 1:
        raise Stop("發現多份安裝，請先確認保留哪份：" + "、".join(map(str, sorted(found))))
    if custom and not Path(custom).expanduser().is_dir():
        raise Stop("CODEX_REVIEWER_SKILL_DIR 指向不存在的目錄，請先確認設定。")
    target = next(iter(found), primary.resolve())
    # A project override may shadow a successful user-level installation.
    for parent in (Path.cwd(), *Path.cwd().parents):
        candidate = parent / ".agents" / "skills" / NAME
        if os.path.lexists(candidate) and candidate.resolve() != target:
            raise Stop(f"另有專案版技能，未變更任何副本：{candidate}")
        if (parent / ".git").exists():
            break
    return target


def check_checkout(target):
    if Path(git(target, "rev-parse", "--show-toplevel")).resolve() != target:
        raise Stop("技能不是獨立的 Git 專案，請確認安裝來源。")
    url = git(target, "remote", "get-url", "origin").rstrip("/").removesuffix(".git")
    allowed = {REPO.removesuffix(".git"), "git@github.com:BIGWOO/codex-reviewer",
               "ssh://git@github.com/BIGWOO/codex-reviewer"}
    if url.lower() not in {item.lower() for item in allowed}:
        raise Stop("origin 並非 BIGWOO/codex-reviewer，保留原目錄。")
    if git(target, "rev-parse", "--abbrev-ref", "HEAD") != "main":
        raise Stop("目前不在 main，請先確認本機分支。")
    if git(target, "status", "--porcelain", "--untracked-files=all"):
        raise Stop("技能目錄有本機修改或未追蹤檔案，請先保存或移出。")
    return git(target, "rev-parse", "HEAD")


def fast_forward(target, before):
    # Fetch the exact release, never a moving development branch or a stale local tag.
    git(target, "fetch", "--no-tags", "origin", f"refs/tags/{VERSION}")
    commit = git(target, "rev-parse", "FETCH_HEAD^{commit}")
    if before != commit:
        if git(target, "merge-base", before, commit) != before:
            raise Stop("本機有額外提交或版本較新，不會降版或重寫歷史。")
        if check_checkout(target) != before:
            raise Stop("檢查期間版本改變，請重新執行。")
        git(target, "merge", "--ff-only", "--no-overwrite-ignore", commit)
    return commit


def verify_copy(target, staged):
    # Recognize historical ZIPs and manually copied subsets without trusting their code.
    if target.name != NAME or target.parent.name != "skills":
        raise Stop("只會搬移標準技能目錄內的副本，請先確認自訂位置。")
    required = {"SKILL.md", "scripts/codex_review.py"}
    files = {}
    for path in target.rglob("*"):
        if path.is_symlink() or (os.name == "nt" and path.lstat().st_file_attributes & 0x400):
            raise Stop(f"手動安裝內有連結，請先確認：{path}")
        if path.is_dir() or path.name == ".DS_Store" or "__pycache__" in path.parts:
            continue
        if not path.is_file():
            raise Stop(f"手動安裝內有特殊檔案：{path}")
        files[path.relative_to(target).as_posix()] = path
    if not required <= files.keys():
        raise Stop("無法辨識原安裝來源，保留原目錄。")
    for tag in (VERSION, "v3.0.0", "v261001"):
        manifest = git(staged, "ls-tree", "-r", "--name-only", tag).splitlines()
        if not files.keys() <= set(manifest):
            continue
        def matches(name):
            expected = subprocess.check_output(
                ["git", "-C", str(staged), "show", f"{tag}:{name}"], timeout=30
            )
            actual = files[name].read_bytes()
            return actual == expected or (b"\0" not in expected and actual.replace(b"\r\n", b"\n") == expected)
        if all(matches(name) for name in sorted(files)):
            return tag
    raise Stop("手動副本含客製檔案或不是可核對的發布版本，保留原目錄。")


def install(target, *, migrate=False, dry_run=False):
    print(f"目標 {target} · {VERSION}")
    checkout = os.path.lexists(target / ".git")
    before = check_checkout(target) if checkout else None
    if before:
        print(f"原提交 {before}")
    elif target.exists() and not migrate:
        raise Stop("發現手動安裝。確認要核對並備份搬移時，加入 --migrate。")
    if dry_run:
        print("僅檢查本機位置與 Git 狀態，未下載、搬移或驗證環境。")
        return
    if checkout:
        commit = fast_forward(target, before)
    else:
        # Stage outside the skill search path on the same filesystem.
        target.parent.mkdir(parents=True, exist_ok=True)
        base = target.parent.parent
        with tempfile.TemporaryDirectory(dir=base, prefix=".reviewer-") as tmp:
            staged = Path(tmp) / NAME
            git(base, "clone", "--quiet", "--no-checkout", REPO, str(staged))
            git(staged, "checkout", "--quiet", "-B", "main", f"refs/tags/{VERSION}")
            commit = check_checkout(staged)
            backup = None
            if os.path.lexists(target):
                if not migrate or not target.is_dir() or target.resolve() != target:
                    raise Stop("目標已變更，請重新檢查。")
                previous = verify_copy(target, staged)
                backup = Path(tempfile.mkdtemp(dir=base, prefix="codex-reviewer-backup-")) / NAME
                print(f"保留 {previous} 副本於 {backup}", flush=True)
                target.rename(backup)
            try:
                staged.rename(target)
            except OSError:
                if backup and not os.path.lexists(target):
                    backup.rename(target)
                raise
    if check_checkout(target) != commit:
        raise Stop("安裝後版本不符，請檢查技能目錄。")
    print(f"已核對 {VERSION} · {commit}")


def bootstrap_cli():
    """Use the official user installer without changing the shell's execution policy."""
    windows = os.name == "nt"
    script = "install.ps1" if windows else "install.sh"
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / script
        with urllib.request.urlopen("https://chatgpt.com/codex/" + script, timeout=45) as response:
            file.write_bytes(response.read())
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-File"] if windows else ["sh"]
        env = {**os.environ, "CODEX_NON_INTERACTIVE": "1"}
        # Keep an existing launcher (including an npm shim) intact.
        default = (Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Programs/OpenAI/Codex/bin"
                   if windows else Path.home() / ".local/bin")
        visible = Path(env.get("CODEX_INSTALL_DIR") or default).expanduser()
        if any(os.path.lexists(visible / name) for name in ("codex", "codex.exe", "codex.cmd")):
            home = Path(env.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
            env["CODEX_INSTALL_DIR"] = str(home / "packages" / "reviewer-bin")
        result = subprocess.run(
            [*command, str(file)], env=env,
            stdin=subprocess.DEVNULL, timeout=300,
        )
        if result.returncode:
            raise Stop("官方獨立版安裝失敗。請檢查網路、權限與公司政策，完成後重跑。")


def ensure_cli(target):
    sys.path.insert(0, str(target / "scripts"))
    try:
        from codex_reviewer.catalog import CODEX_BIN_ENV, INSTALL_NPM, CodexBinary
    finally:
        sys.path.pop(0)

    def supported(paths):
        return any(CodexBinary._classify_install_method(path) != INSTALL_NPM
                   and CodexBinary._inspect("codex", path, 10).supported for path in paths)

    pin = os.environ.get(CODEX_BIN_ENV)
    if supported(CodexBinary._explicit_candidates(pin) if pin else CodexBinary._path_candidates("codex")):
        return
    if pin:
        raise Stop(f"{CODEX_BIN_ENV} 指定的執行檔不存在、過舊或依賴 npm，請先確認設定。")
    print("找不到合用的非 npm 版，準備執行 OpenAI 官方獨立版安裝程式。", flush=True)
    bootstrap_cli()
    if not supported(CodexBinary._path_candidates("codex")):
        raise Stop("安裝後仍找不到合用的獨立版 CLI，請檢查安裝位置與 PATH。")


def validate(target, require_native):
    cli = [sys.executable, "-E", "-B", "-S", str(target / "scripts" / "codex_review.py")]
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "example"
        project.mkdir()
        git(project, "init", "--quiet")
        (project / "example.py").write_text("total = 2 * 3\n", encoding="utf-8")

        def run(mode, *args):
            output = Path(tmp) / (mode + ".json")
            proc = subprocess.run(
                [*cli, mode, "--no-update-check", "--cd", str(project), "--result-json",
                 str(output), *args], cwd=target, capture_output=True, timeout=180,
            )
            if not output.is_file():
                raise Stop(f"{mode} 無法產生結果，請在技能目錄執行 scripts/codex_review.py doctor。")
            data = json.loads(output.read_text(encoding="utf-8"))
            return proc.returncode == 0 and data.get("success") is True, data

        ok, health = run("doctor")
        method = health.get("install_method")
        print(f"Codex CLI {health.get('version')} · {method} · {health.get('binary')}")
        checks = {row["name"]: row for row in health.get("diagnostics", [])}
        login = checks.get("auth_config", {}).get("detail", {}).get("credentials", {})
        print(f"本機登入狀態 {login.get('status', '未檢查')}，未驗證遠端模型權限。")
        if not ok:
            failed = [k for k, row in checks.items() if row["status"] in ("fail", "incomplete")]
            if login.get("status") == "fail":
                print("請用上列 CLI 執行 login，完成本人登入後重跑。")
            if "binary" in failed:
                print("請確認 Codex CLI 版本，或加 --ensure-cli 安裝官方獨立版。")
            raise Stop("doctor 未通過：" + "、".join(failed))
        if require_native and method == "npm":
            raise Stop("仍選到 npm 版，請檢查 PATH 及 CODEX_REVIEWER_CODEX_BIN。")
        ok, plan = run("review", "--dry-run", "--uncommitted")
        if not (ok and plan.get("execution_status") == "not_run"
                and plan.get("binary") == health.get("binary")
                and plan.get("model") == "gpt-6.3-astra" and plan.get("effort") == "high"):
            raise Stop("審查試跑未通過，請核對 CLI、模型清單與 Git 環境。")
        print("doctor 與試跑通過 · gpt-6.3-astra / high · 未執行模型審查。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="只檢查本機安裝位置與狀態")
    parser.add_argument("--migrate", action="store_true", help="核對並備份手動安裝")
    parser.add_argument("--ensure-cli", action="store_true", help="必要時安裝官方獨立版 CLI")
    args = parser.parse_args(argv)
    print(f"{platform.system()} {platform.machine()} · Python {platform.python_version()} · {sys.executable}")
    try:
        if sys.version_info < (3, 10) or not shutil.which("git"):
            raise Stop("需要 Python 3.10 以上與 Git，請先安裝後重跑。")
        print(git(Path.cwd(), "--version"))
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            if os.environ.get(key):
                raise Stop(f"請在沒有設定 {key} 的新終端機執行。")
        target = locate(Path.home())
        install(target, migrate=args.migrate, dry_run=args.dry_run)
        if not args.dry_run:
            if args.ensure_cli:
                ensure_cli(target)
            validate(target, args.ensure_cli)
            print("請開新對話確認載入位置。若仍使用舊版，請重新啟動 App。")
        return 0
    except (Stop, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"未完成：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
