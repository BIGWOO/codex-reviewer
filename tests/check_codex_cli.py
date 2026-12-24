"""Check a real Codex CLI without signing in or running inference."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from scripts.codex_reviewer.catalog import DEFAULT_MODEL, PRESET_EFFORTS, CodexBinary
from scripts.codex_reviewer.commands import BOUNDED_DISABLED_FEATURES

# Keep the acceptance criteria independent of the reviewer's launch flags.
REQUIRED_DISABLED_FEATURES = {
    "shell_tool", "plugins", "apps", "multi_agent", "multi_agent_v2", "hooks",
    "code_mode", "code_mode_only", "code_mode_host",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("standalone", "npm"), required=True)
    parser.add_argument("--version", required=True, help="Exact version or latest for the canary")
    parser.add_argument("--codex-bin", help="Test a specific launcher instead of PATH discovery")
    args = parser.parse_args()

    cli = CodexBinary.discover(args.codex_bin)
    expected = args.codex_bin or shutil.which("codex")
    if not expected or not cli.supported or cli.path != str(Path(expected).resolve()):
        sys.exit(f"Expected a supported CLI at {expected}, got {cli}")
    if cli.install_method != args.source:
        sys.exit(f"Expected {args.source}, got {cli.install_method} at {cli.path}")
    if args.version != "latest" and cli.version_text != f"codex-cli {args.version}":
        sys.exit(f"Expected {args.version}, got {cli.version_text}")
    print(f"{cli.version_text} ({cli.install_method}) {cli.path}", flush=True)

    def run(*argv):
        return subprocess.run(
            [cli.path, *argv], stdout=subprocess.PIPE, encoding="utf-8",
            check=True, timeout=30,
        ).stdout

    help_text = run("exec", "--help")
    for flag in ("--json", "--output-schema", "--ignore-user-config"):
        if flag not in help_text:
            sys.exit(f"codex exec missing {flag}")
    run("exec", "review", "--help")
    run("update", "--help")
    if "--disable" not in run("--help"):
        sys.exit("codex missing --disable")

    missing = REQUIRED_DISABLED_FEATURES.difference(BOUNDED_DISABLED_FEATURES)
    if missing:
        sys.exit(f"Missing required --disable flags: {', '.join(sorted(missing))}")
    flags = [arg for feature in BOUNDED_DISABLED_FEATURES for arg in ("--disable", feature)]
    features = run("-c", "agents.enabled=false", *flags, "features", "list")
    states = {p[0]: p[-1] for line in features.splitlines() if len(p := line.split()) >= 3}
    for feature in BOUNDED_DISABLED_FEATURES:
        if states.get(feature) != "false":
            sys.exit(f"Could not verify disabled feature: {feature}")

    catalog = json.loads(run("debug", "models", "--bundled"))
    models = {m["slug"]: m for m in catalog["models"]}
    model = models[DEFAULT_MODEL]
    efforts = {r["effort"] for r in model["supported_reasoning_levels"]}
    if not efforts or not set(PRESET_EFFORTS.values()) <= efforts or model["context_window"] <= 0:
        sys.exit(f"Invalid {DEFAULT_MODEL} capabilities: {efforts}")
    print(f"OK: CLI flags, disabled tools, {DEFAULT_MODEL} presets and context window")

    if sys.platform == "darwin":
        git = subprocess.check_output(["xcrun", "--find", "git"], encoding="utf-8").strip()
        sandbox = ("sandbox", "-P", ":read-only", "-C", str(Path.cwd()), git)
        run(*sandbox, "status", "--short")
        run(*sandbox, "diff", "--stat")
        print("OK: macOS read-only sandbox Git status and diff")


if __name__ == "__main__":
    main()
