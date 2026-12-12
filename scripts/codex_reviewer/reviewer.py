"""High-level review modes, validation, and explicit doctor diagnostics."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from .bounded import BoundedPacket, checked_packet
from .catalog import (
    DEFAULT_MODEL,
    DEFAULT_PRESET,
    INSTALL_NPM,
    PRESET_EFFORTS,
    MIN_CODEX_VERSION,
    CodexBinary,
    ModelCatalog,
    ModelSelection,
    PresetResolutionError,
    format_version,
    resolve_model_selection,
)
from .compat import restrict_file_permissions
from .commands import BOUNDED_DISABLED_FEATURES, CommandBuilder, CommandSpec
from .diagnostics import DEFAULT_DIAGNOSTIC_TIMEOUT, cli_health_checks
from .gate import PASSING_GATE_STATUSES, derive_bundled_gate
from .result import ReviewResult, error_result
from .runner import CodexProcessRunner, review_directory
from .scope import (
    DiffMetrics,
    GitInspector,
    ManifestScope,
    ReviewScope,
    ScopeError,
    combine_metrics,
    developer_git_environment,
    large_diff_error,
    load_scope_manifest,
    protect_sources,
)
from .updates import prepare_codex_binary
from .schema import (SchemaValidationError, bundled_error, load_validator, result_error,
                     recheck_schema, recheck_outcomes)
from .prompts import DEFAULT_REVIEW_CRITERIA, READABLE_REVIEW
from .locations import validate_locations


DEFAULT_REASONING_EFFORT = PRESET_EFFORTS[DEFAULT_PRESET]
DEFAULT_TIMEOUT = 300
DEFAULT_IDLE_TIMEOUT = 180
DEFAULT_BOUNDED_TIMEOUT = 600
DEFAULT_BOUNDED_IDLE_TIMEOUT = 0
DEFAULT_MAX_CHANGED_FILES = 40
DEFAULT_MAX_DIFF_LINES = 3000
MAX_EXPLICIT_FILES = 15
MAX_EXPLICIT_LINES = 1200
UNCOMMITTED_FILE_WARNING_THRESHOLD = 10
COMPATIBILITY_CODEX_VERSION = MIN_CODEX_VERSION
SOURCE_REVIEWED_CODEX_VERSION = (0, 177, 3)
BUNDLED_SCHEMA = (
    Path(__file__).resolve().parents[2] / "references" / "review_output_schema.json"
)


def _private_output(path, flags):
    descriptor = os.open(path, flags, 0o600)
    try:
        restrict_file_permissions(descriptor)
        return descriptor
    except OSError:
        os.close(descriptor)
        raise


def _version_failure(binary: CodexBinary) -> str:
    path = binary.path or "<not found>"
    actual = binary.version_text or binary.error or "unknown"
    minimum = format_version(MIN_CODEX_VERSION)
    return (
        f"Codex CLI {minimum}+ is required. Selected path: {path}; reported version: {actual}. "
        "Install or update Codex CLI explicitly, or run `doctor --force-update-check` "
        "without an explicit binary pin to repair the detected installation source."
    )


def load_catalog(binary: CodexBinary) -> Tuple[ModelCatalog, List[str]]:
    """Try refreshed catalog first, then the selected binary's bundled catalog."""
    catalog = ModelCatalog.load(binary)
    return catalog, list(catalog.warnings)


class CodexReviewer:
    """Compatibility facade over the v3 command, catalog, scope, and output modules."""

    def __init__(
        self,
        model: Optional[str] = None,
        json_output: bool = True,
        long_context: bool = False,
        cwd: Optional[str] = None,
        add_dirs: Optional[Sequence[str]] = None,
        schema_file: Optional[str] = None,
        timeout: Optional[int] = None,
        idle_timeout: Optional[int] = None,
        skip_git_repo_check: bool = False,
        reasoning_effort: Optional[str] = None,
        output_file: Optional[str] = None,
        last_message_output: Optional[str] = None,
        ephemeral: bool = True,
        ignore_user_config: bool = False,
        ignore_rules: bool = False,
        search: bool = False,
        images: Optional[Sequence[str]] = None,
        context_window: Optional[int] = None,
        auto_compact_token_limit: Optional[int] = None,
        review_range: Optional[str] = None,
        scope_manifest: Optional[str] = None,
        allow_large_diff: bool = False,
        max_changed_files: int = DEFAULT_MAX_CHANGED_FILES,
        max_diff_lines: int = DEFAULT_MAX_DIFF_LINES,
        max_tool_calls: Optional[int] = None,
        max_jsonl_bytes: Optional[int] = None,
        *,
        extra_outputs: Sequence[str] = (),
        codex_bin: Optional[str] = None,
        preset: str = DEFAULT_PRESET,
        instructions: Optional[str] = None,
        profile: Optional[str] = None,
        strict_config: bool = False,
        fast: bool = False,
        dry_run: bool = False,
        minimal_context: bool = True,
        update_check: Optional[bool] = None,
        force_update_check: bool = False,
    ):
        self.explicit_model = model
        self.explicit_effort = reasoning_effort
        self.json_output = json_output
        self.long_context = long_context
        self.cwd = str(Path(cwd).expanduser().resolve()) if cwd else None
        self.add_dirs = [
            str(Path(item).expanduser().resolve()) for item in (add_dirs or [])
        ]
        self.schema_file = (
            str(Path(schema_file).expanduser().resolve()) if schema_file else None
        )
        self._timeout_override = timeout
        self._idle_override = idle_timeout
        self.timeout = DEFAULT_TIMEOUT if timeout is None else timeout
        self.idle_timeout = DEFAULT_IDLE_TIMEOUT if idle_timeout is None else idle_timeout
        self.skip_git_repo_check = skip_git_repo_check
        self.output_file = output_file
        self.extra_outputs = extra_outputs
        self.last_message_output = last_message_output
        self.ephemeral = ephemeral
        self.ignore_user_config = ignore_user_config
        self.ignore_rules = ignore_rules
        self.search = search
        self.images = [
            str(Path(item).expanduser().resolve()) for item in (images or [])
        ]
        self.context_window = context_window
        self.auto_compact_token_limit = auto_compact_token_limit
        self.review_range = review_range
        self.scope_manifest = (
            str(Path(scope_manifest).expanduser().resolve()) if scope_manifest else None
        )
        self.allow_large_diff = allow_large_diff
        self.max_changed_files = max_changed_files
        self.max_diff_lines = max_diff_lines
        self.max_tool_calls = max_tool_calls
        self.max_jsonl_bytes = max_jsonl_bytes
        self.preset = preset
        self.instructions = instructions or ""
        self.profile = profile
        self.strict_config = strict_config
        self.fast = fast
        self.dry_run = dry_run
        self.minimal_context = minimal_context
        self.binary, self.update_outcome = prepare_codex_binary(
            codex_bin,
            check_updates=False if dry_run else update_check,
            force_update=False if dry_run else force_update_check,
        )
        self.catalog: Optional[ModelCatalog] = None
        self.selection: Optional[ModelSelection] = None
        self._base_warnings: List[str] = list(self.update_outcome.warnings)
        self.git_path: Optional[str] = None
        self._resource_roots: List[str] = []
        self._manifest_scopes: List[ManifestScope] = []

    def _with_runtime(self, result: Dict[str, object]) -> Dict[str, object]:
        result["install_method"] = self.binary.install_method
        result["update"] = self.update_outcome.to_dict()
        return result

    def _prepare(
        self,
        *,
        native: bool,
        effort_override: Optional[str] = None,
        failure_mode: Optional[str] = None,
    ) -> Optional[Dict[str, object]]:
        mode = failure_mode or ("native" if native else "generic")
        if not self.binary.path or self.binary.error or not self.binary.supported:
            return self._failure(mode, _version_failure(self.binary))
        if self.binary.version and self.binary.version > COMPATIBILITY_CODEX_VERSION:
            verified = format_version(COMPATIBILITY_CODEX_VERSION)
            warning = (
                f"Codex CLI {self.binary.version_text} is newer than compatibility baseline {verified}; "
                f"using capability restrictions source-reviewed through {format_version(SOURCE_REVIEWED_CODEX_VERSION)}; "
                "newer CLI inference behavior has not been acceptance-tested"
            )
            if warning not in self._base_warnings:
                self._base_warnings.append(warning)

        if self.catalog is None:
            self.catalog, catalog_warnings = load_catalog(self.binary)
            self._base_warnings.extend(catalog_warnings)
        try:
            self.selection = resolve_model_selection(
                self.preset,
                self.catalog,
                explicit_model=self.explicit_model,
                explicit_effort=effort_override or self.explicit_effort,
            )
        except PresetResolutionError as exc:
            return self._failure(mode, str(exc))
        self._base_warnings.extend(
            warning
            for warning in self.selection.warnings
            if warning not in self._base_warnings
        )

        if native and (self.preset == "ultra" or self.selection.effort == "ultra"):
            return self._failure(
                "native",
                "Native review disables collaboration and does not support Ultra; use a generic review mode",
            )
        if native and self.selection.effort not in {
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
        }:
            return self._failure(
                "native", "Native review reasoning effort cannot exceed max"
            )
        validation_error = self._validate_capabilities(native=native)
        if validation_error:
            return self._failure(mode, validation_error)
        return None

    def _validate_capabilities(self, *, native: bool) -> Optional[str]:
        if self.timeout <= 0:
            return "--timeout must be greater than zero"
        if self.idle_timeout < 0:
            return "--idle-timeout cannot be negative"
        if self.max_changed_files < 0 or self.max_diff_lines < 0:
            return "Large-diff thresholds cannot be negative"
        if self.max_tool_calls is not None and self.max_tool_calls < 0:
            return "--max-tool-calls cannot be negative"
        if self.max_jsonl_bytes is not None and self.max_jsonl_bytes < 1:
            return "--max-jsonl-bytes must be greater than zero"
        if not self.json_output and (
            self.max_tool_calls is not None or self.max_jsonl_bytes is not None
        ):
            return "--max-tool-calls and --max-jsonl-bytes require JSONL output"
        if self.cwd and not Path(self.cwd).is_dir():
            return f"Working directory does not exist: {self.cwd}"
        for directory in self.add_dirs:
            if not Path(directory).is_dir():
                return f"Additional directory does not exist: {directory}"
        if self.profile and self.ignore_user_config:
            return (
                "--profile cannot be combined with --ignore-user-config or --isolated"
            )
        if native:
            if self.instructions:
                return (
                    "Native review scope cannot be combined with --instructions; "
                    "use structured-review or another generic mode"
                )
            if self.schema_file:
                return (
                    "Native review cannot use --schema: "
                    "use structured-review or generic mode"
                )
            if self.images:
                return (
                    "Native review cannot use --image: "
                    "use generic mode"
                )
            if self.search:
                return "Native review disables web search; use generic mode"

        if self.schema_file:
            schema_error = self._validate_schema(Path(self.schema_file))
            if schema_error:
                return schema_error
        for image in self.images:
            if not Path(image).is_file():
                return f"Image does not exist: {image}"

        assert self.catalog is not None and self.selection is not None
        model_info = self.catalog.get(self.selection.model)
        if self.fast:
            if model_info is None:
                return "--fast requires a valid model catalog entry"
            if "fast" not in model_info.service_tiers:
                return f"Model {self.selection.model} does not declare the Fast tier"
        if self.long_context:
            warning = "--long-context is deprecated; use explicit --context-window/--auto-compact-token-limit"
            if warning not in self._base_warnings:
                self._base_warnings.append(warning)
            if self.context_window is None:
                if model_info is None:
                    return "--long-context requires a valid model catalog entry"
                limit = model_info.max_context_window or model_info.context_window
                if limit is None:
                    return f"Model catalog does not declare a context limit for {self.selection.model}"
                self.context_window = limit
        if self.context_window is not None or self.auto_compact_token_limit is not None:
            if model_info is None:
                return "Explicit context settings require a valid model catalog entry"
            limit = model_info.max_context_window or model_info.context_window
            if limit is None:
                return f"Model catalog does not declare a context limit for {self.selection.model}"
            if self.context_window is not None and not 0 < self.context_window <= limit:
                return f"--context-window must be between 1 and catalog limit {limit}"
            effective_window = self.context_window or limit
            if (
                self.auto_compact_token_limit is not None
                and not 0 < self.auto_compact_token_limit <= effective_window
            ):
                return f"--auto-compact-token-limit must be between 1 and {effective_window}"
        return None

    @staticmethod
    def _validate_schema(path: Path) -> Optional[str]:
        if not path.is_file():
            return f"JSON Schema does not exist: {path}"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return f"Invalid JSON Schema {path}: {exc}"
        if not isinstance(payload, Mapping) or payload.get("type") != "object":
            return f"JSON Schema must describe an object: {path}"
        return None

    def _inspector(self) -> GitInspector:
        root = self.cwd or os.getcwd()
        inspector = GitInspector(root)
        self.git_path = inspector.git_path
        return inspector

    def _scope_payload(
        self, scope: ReviewScope
    ) -> Tuple[Optional[Dict[str, object]], List[str], Optional[str]]:
        warnings = list(self._base_warnings)
        metrics: Optional[DiffMetrics] = None
        root = str(Path(self.cwd or os.getcwd()).expanduser().resolve())
        self._resource_roots = list(dict.fromkeys(
            GitInspector(path).root() for path in (root, *self.add_dirs)
        ))
        self._manifest_scopes = []
        if self.scope_manifest and self.review_range:
            return None, warnings, "--scope-manifest cannot be combined with --review-range"
        if self.scope_manifest:
            if scope.kind != "custom":
                return (
                    None,
                    warnings,
                    "--scope-manifest is only valid for generic custom scopes",
                )
            try:
                entries = load_scope_manifest(self.scope_manifest)
                measured: List[Tuple[str, DiffMetrics]] = []
                manifest_payload: List[Dict[str, object]] = []
                for entry in entries:
                    inspector = GitInspector(entry.repo)
                    entry = ManifestScope(inspector.root(), inspector.resolve(entry.scope))
                    if any(prev.repo == entry.repo for prev in self._manifest_scopes):
                        raise ScopeError("Manifest lists the same repository more than once")
                    self._manifest_scopes.append(entry)
                    if self.git_path is None:
                        self.git_path = inspector.git_path
                    entry_metrics = inspector.metrics(entry.scope)
                    measured.append((entry.repo, entry_metrics))
                    warnings.extend(inspector.environment_warnings)
                    warnings.extend(entry_metrics.warnings)
                    item: Dict[str, object] = dict(entry.to_dict())
                    item["metrics"] = entry_metrics.to_dict()
                    manifest_payload.append(item)
                    if entry.repo not in self._resource_roots:
                        self._resource_roots.append(entry.repo)
                    if entry.repo != root and entry.repo not in self.add_dirs:
                        self.add_dirs.append(entry.repo)
                metrics = combine_metrics(measured)
            except ScopeError as exc:
                return None, warnings, str(exc)
        else:
            manifest_payload = []
        use_review_range = bool(self.review_range and scope.kind == "custom")
        sizing_scope = (
            ReviewScope("range", self.review_range) if use_review_range else scope
        )
        if self.review_range and not use_review_range:
            return None, warnings, "--review-range 只適用於通用模式，請移除它或改用 custom"

        if metrics is None and sizing_scope.kind != "custom":
            try:
                inspector = self._inspector()
                sizing_scope = inspector.resolve(sizing_scope)
                if scope.kind == "base":
                    head = inspector.resolve(ReviewScope("commit", "HEAD")).value
                    metrics = inspector.metrics(ReviewScope("range", f"{sizing_scope.value}...{head}"))
                else:
                    metrics = inspector.metrics(sizing_scope)
            except ScopeError as exc:
                return None, warnings, str(exc)
            if metrics:
                warnings.extend(metrics.warnings)
                if (
                    scope.kind == "uncommitted"
                    and metrics.changed_files > UNCOMMITTED_FILE_WARNING_THRESHOLD
                ):
                    warnings.append(
                        f"--uncommitted includes {metrics.changed_files} files; consider a narrower task or module scope"
                    )
        elif metrics is None:
            # Resolve developer Git for every review so the child shell never falls back
            # to Apple's /usr/bin/git shim inside a read-only sandbox.
            inspector = self._inspector()
            warnings.extend(inspector.environment_warnings)

        assert self.selection is not None
        if self.preset == "deep" and scope.kind == "custom" and metrics is None:
            return (
                None,
                warnings,
                "Deep custom review requires complete preflight sizing via --scope-manifest or --review-range",
            )
        if self.selection.effort == "max":
            if self.allow_large_diff:
                return (
                    None,
                    warnings,
                    "Explicit max cannot be combined with --allow-large-diff",
                )
            if metrics is None:
                return (
                    None,
                    warnings,
                    "Explicit max requires a completely sized Git scope",
                )
            scope_repositories = (
                {entry.repo for entry in self._manifest_scopes}
                if self._manifest_scopes
                else set(self._resource_roots)
            )
            if len(scope_repositories) != 1:
                return None, warnings, "Explicit max is limited to one repository"
            if (
                metrics.changed_files > MAX_EXPLICIT_FILES
                or metrics.changed_lines > MAX_EXPLICIT_LINES
            ):
                return (
                    None,
                    warnings,
                    "Explicit max is limited to "
                    f"{MAX_EXPLICIT_FILES} files and {MAX_EXPLICIT_LINES} changed lines; "
                    f"measured {metrics.changed_files} files and {metrics.changed_lines} lines",
                )

        if metrics is not None and not self.allow_large_diff:
            error = large_diff_error(
                metrics,
                sizing_scope,
                self.max_changed_files,
                self.max_diff_lines,
            )
            if error:
                return None, warnings, error

        payload: Dict[str, object] = dict(scope.to_dict())
        payload["repository"] = self._resource_roots[0]
        if sizing_scope.value:
            payload["resolved_value"] = sizing_scope.value
        if scope.kind == "base":
            payload["resolved_head"] = head
        if metrics is not None:
            payload["metrics"] = metrics.to_dict()
            if scope.kind == "uncommitted":
                try:
                    payload["workspace_digest"] = GitInspector(self._resource_roots[0]).workspace_digest(metrics.paths)
                except (ScopeError, OSError, subprocess.SubprocessError) as exc:
                    return None, warnings, str(exc)
        if manifest_payload:
            payload["manifest"] = manifest_payload
        if use_review_range:
            payload["preflight_range"] = self.review_range
        return payload, list(dict.fromkeys(warnings)), None

    def _builder(
        self, *, schema_file: Optional[str] = None, no_tools: bool = False
    ) -> CommandBuilder:
        assert self.selection is not None
        return CommandBuilder(
            binary=self.binary,
            model=self.selection.model,
            effort=self.selection.effort,
            cwd=self.cwd,
            add_dirs=self.add_dirs,
            profile=self.profile,
            strict_config=self.strict_config,
            skip_git_repo_check=self.skip_git_repo_check,
            ephemeral=self.ephemeral,
            ignore_user_config=self.ignore_user_config,
            ignore_rules=self.ignore_rules,
            json_output=self.json_output,
            last_message_output=self.last_message_output,
            search=self.search,
            images=self.images,
            schema_file=schema_file if schema_file is not None else self.schema_file,
            service_tier="fast" if self.fast else None,
            context_window=self.context_window,
            auto_compact_token_limit=self.auto_compact_token_limit,
            git_path=self.git_path,
            minimal_context=self.minimal_context,
            no_tools=no_tools,
        )

    def _execute(
        self,
        spec: CommandSpec,
        *,
        mode: str,
        scope_payload: Mapping[str, object],
        warnings: Sequence[str],
        output_file: Optional[str] = None,
        structured: bool = False,
        validate_bundled_shape: bool = False,
        packet: Optional[BoundedPacket] = None,
        sensitive_values: Sequence[str] = (),
    ) -> Dict[str, object]:
        assert self.selection is not None
        validator = None
        if structured and not validate_bundled_shape:
            if self.schema_file is None:
                return self._failure(mode, "Custom structured review requires a schema")
            try:
                validator = load_validator(Path(self.schema_file))
            except SchemaValidationError as exc:
                return self._failure(mode, str(exc))
        for warning in warnings:
            print(f"[codex-review] warning: {warning}", file=sys.stderr, flush=True)
        if self.dry_run:
            return self._with_runtime(
                ReviewResult(
                    success=True,
                    mode=mode,
                    binary=self.binary.path,
                    version=self.binary.version_string,
                    scope=scope_payload,
                    model=self.selection.model,
                    effort=self.selection.effort,
                    timeout=self.timeout,
                    idle_timeout=self.idle_timeout,
                    hard_timeout=self.timeout,
                    service_tier="fast" if self.fast else None,
                    warnings=list(warnings),
                    command=spec.display_command,
                    final=f"Dry run: {spec.display_command}",
                    execution_status="not_run",
                    duration_ms=0,
                ).to_dict()
            )

        try:
            protect_sources(scope_payload, (
                output_file or self.output_file, self.last_message_output, *self.extra_outputs,
            ))
        except (ValueError, OSError, RuntimeError) as exc:
            return dict(self._failure(mode, str(exc)), output_conflict=True)
        runner = CodexProcessRunner(
            self.binary,
            timeout=self.timeout,
            idle_timeout=self.idle_timeout,
            json_output=self.json_output,
            output_file=output_file or self.output_file,
            last_message_output=self.last_message_output,
            env=spec.environment,
            max_tool_calls=self.max_tool_calls,
            max_jsonl_bytes=self.max_jsonl_bytes,
        )
        result = runner.run(
            spec.argv,
            stdin_payload=spec.stdin_payload,
            sensitive_values=tuple(sensitive_values) + (spec.stdin_payload or "",),
            mode=mode,
            scope=scope_payload,
            model=self.selection.model,
            effort=self.selection.effort,
            service_tier="fast" if self.fast else None,
            warnings=warnings,
            lock_keys=[f"root:{root}" for root in self._resource_roots],
        )
        result = self._with_runtime(result)
        if validate_bundled_shape and not result.get("success"):
            result["review_verdict"] = "inconclusive"
            result["gate_status"] = "inconclusive"
        if structured and result.get("success"):
            final = result.get("final_result")
            if not isinstance(final, str) or not final.strip():
                result["success"] = False
                result["error"] = "Structured review completed without a final result"
                if validate_bundled_shape:
                    result["review_verdict"] = "inconclusive"
                    result["gate_status"] = "inconclusive"
                return result
            try:
                structured_result = json.loads(final)
            except json.JSONDecodeError as exc:
                result["success"] = False
                result["error"] = f"Structured review returned invalid JSON: {exc}"
                if validate_bundled_shape:
                    result["review_verdict"] = "inconclusive"
                    result["gate_status"] = "inconclusive"
                return result
            if validate_bundled_shape:
                try:
                    self._evaluate_review(result, structured_result, scope_payload, packet)
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    result.update(success=False, error=str(exc), review_verdict="inconclusive",
                                  gate_status="inconclusive")
            elif validator is not None:
                validation_error = result_error(validator, structured_result)
                if validation_error:
                    result["success"] = False
                    result["error"] = validation_error
                    result["review_verdict"] = "inconclusive"
                    result["gate_status"] = "inconclusive"
            result["structured_result"] = structured_result
        return result

    def _evaluate_review(self, result, payload, scope, packet):
        errors = {}
        error = bundled_error(payload, recheck=bool(scope.get("recheck")), invalid=errors)
        if error:
            raise ValueError(error)
        locations = validate_locations(scope, payload["findings"], packet, errors=errors)
        if scope.get("workspace_digest"):
            inspector = GitInspector(scope["repository"])
            if packet:
                paths = scope["files"]
            else:
                paths = inspector.metrics(ReviewScope("uncommitted")).paths
                if paths != scope["metrics"]["paths"]:
                    raise ValueError("審查期間變更清單已改變，請核對新差異")
            if inspector.workspace_digest(paths) != scope["workspace_digest"]:
                raise ValueError("受審內容在審查期間有變動，請先核對新差異")

        gaps = list(payload["evidence_gaps"])
        if packet:
            gaps.extend(packet.evidence_gaps)
        elif scope.get("metrics", {}).get("changed_files") == 0:
            gaps.append("指定範圍沒有可審查的差異，請核對比較基準。")
        _, missing = recheck_outcomes(scope, payload, locations)
        gaps.extend(missing)
        result["locations"] = locations
        if errors:
            result["invalid_findings"] = errors
            for index in errors:
                gaps.append(f"原始回覆第 {int(index) + 1} 項的格式或位置無法核實，已排除，請查閱原始結果。")
        result["evidence_gaps"] = list(dict.fromkeys(gaps))
        if errors:
            raise ValueError("Invalid finding location or format: " + next(iter(errors.values())))
        verdict, gate = derive_bundled_gate(dict(payload, evidence_gaps=gaps))
        if (self.preset == "quick" or not self.json_output
                or self.selection.effort in {"low", "medium"}
                or (scope.get("recheck") and gate in PASSING_GATE_STATUSES)):
            gate = "not_evaluated"
        result.update(review_verdict=verdict, gate_status=gate)

    def _failure(
        self, mode: str, message: str, scope: Optional[ReviewScope] = None
    ) -> Dict[str, object]:
        selection = self.selection
        return self._with_runtime(
            ReviewResult(
                success=False,
                mode=mode,
                binary=self.binary.path,
                version=self.binary.version_string,
                scope=scope.to_dict() if scope else None,
                model=selection.model if selection else self.explicit_model,
                effort=selection.effort if selection else self.explicit_effort,
                timeout=self.timeout,
                idle_timeout=self.idle_timeout,
                hard_timeout=self.timeout,
                service_tier="fast" if self.fast else None,
                warnings=list(self._base_warnings),
                error=message,
            ).to_dict()
        )

    def native_review(
        self,
        prompt: str = "",
        base: Optional[str] = None,
        commit: Optional[str] = None,
        uncommitted: bool = False,
        title: Optional[str] = None,
    ) -> Dict[str, object]:
        choices = (
            int(bool(prompt.strip()))
            + int(bool(base))
            + int(bool(commit))
            + int(uncommitted)
        )
        if choices != 1:
            return self._failure(
                "native",
                "native-review requires exactly one of --base, --commit, --uncommitted, or a custom prompt",
            )
        if title and not commit:
            return self._failure("native", "--title can only be used with --commit")
        scope = (
            ReviewScope("base", base)
            if base
            else ReviewScope("commit", commit)
            if commit
            else ReviewScope("uncommitted")
            if uncommitted
            else ReviewScope("custom")
        )
        preparation_error = self._prepare(native=True)
        if preparation_error:
            return preparation_error
        scope_payload, warnings, scope_error = self._scope_payload(scope)
        if scope_error or scope_payload is None:
            return self._failure(
                "native", scope_error or "Could not resolve native scope", scope
            )
        scope = ReviewScope(scope.kind, scope_payload.get("resolved_value"))
        if scope.kind == "commit":
            parents = self._inspector()._run(["rev-list", "--parents", "-1", scope.value])
            if parents.returncode or len(parents.stdout.split()) > 2:
                return self._failure("native", "Use structured-review for first-parent merge review", scope)
        spec = self._builder().native(scope, prompt=prompt or None, title=title)
        return self._execute(
            spec,
            mode="native",
            scope_payload=scope_payload,
            warnings=warnings,
            sensitive_values=(prompt,),
        )

    def structured_review(
        self,
        *,
        base: Optional[str] = None,
        commit: Optional[str] = None,
        uncommitted: bool = False,
        instructions: Optional[str] = None,
    ) -> Dict[str, object]:
        if any(value is not None and not value.strip() for value in (base, commit)):
            return self._failure("structured", "--base 與 --commit 不可為空")
        choices = int(bool(base)) + int(bool(commit)) + int(uncommitted)
        if choices != 1:
            return self._failure(
                "structured",
                "structured-review requires exactly one of --base, --commit, or --uncommitted",
            )
        scope = (
            ReviewScope("base", base)
            if base
            else ReviewScope("commit", commit)
            if commit
            else ReviewScope("uncommitted")
        )
        uses_bundled_schema = self.schema_file is None
        schema = self.schema_file or str(BUNDLED_SCHEMA)
        original_schema = self.schema_file
        self.schema_file = schema
        preparation_error = self._prepare(native=False)
        self.schema_file = original_schema
        if preparation_error:
            return preparation_error
        schema_error = self._validate_schema(Path(schema))
        if schema_error:
            return self._failure("structured", schema_error, scope)
        scope_payload, warnings, scope_error = self._scope_payload(scope)
        if scope_error or scope_payload is None:
            return self._failure(
                "structured", scope_error or "Could not resolve structured scope", scope
            )
        scope = ReviewScope(scope.kind, scope_payload.get("resolved_value"))
        extra = instructions or self.instructions
        prompt = (
            "Act only as a read-only code reviewer. "
            f"{scope.prompt_instruction()} "
            "Inspect the relevant diff, affected callers, tests, schemas, and repository instructions. "
            "Return every discrete actionable defect introduced by this scope, with minimal absolute file and line evidence. "
            "Ignore style-only preferences and unrelated pre-existing issues. "
            "Return only JSON matching the supplied schema."
        )
        prompt += f"\n\nDefault review criteria:\n{DEFAULT_REVIEW_CRITERIA}"
        if scope.kind == "base":
            prompt += f"\nUse the exact diff {scope.value}...{scope_payload['resolved_head']}."
        if uses_bundled_schema:
            prompt += f"\n{READABLE_REVIEW}"
        if extra:
            prompt += f"\n\nAdditional review instructions:\n{extra}"

        def run(reviewer):
            return reviewer._execute(
                reviewer._builder(schema_file=schema).generic(prompt),
                mode="structured",
                scope_payload=scope_payload,
                warnings=warnings,
                structured=True,
                validate_bundled_shape=uses_bundled_schema,
                sensitive_values=(extra,),
            )

        if scope.kind != "uncommitted" or not uses_bundled_schema or self.dry_run:
            return run(self)
        try:
            return self._defer_new_outputs(Path(scope_payload["repository"]), run)
        except OSError as exc:
            return self._failure("structured", str(exc), scope)

    def _defer_new_outputs(self, root, run):
        """Publish new in-tree logs after checking the entire workspace."""
        pending = {}
        for attribute in ("output_file", "last_message_output"):
            value = getattr(self, attribute)
            if value:
                path = Path(value).expanduser()
                if not path.exists() and path.parent.resolve().is_relative_to(root):
                    pending[attribute] = path
        if not pending:
            return run(self)

        reviewer = copy.copy(self)
        reviewer.extra_outputs = (*self.extra_outputs, *pending.values())
        with tempfile.TemporaryDirectory(prefix="codex-review-output-", dir=review_directory(root)) as directory:
            for attribute in pending:
                setattr(reviewer, attribute, str(Path(directory) / attribute))
            result = run(reviewer)
            for attribute, destination in pending.items():
                source = Path(directory) / attribute
                if not source.exists():
                    continue
                try:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    # A concurrent creator owns the destination even on review failure.
                    with source.open("rb") as src, open(destination, "xb", opener=_private_output) as dst:
                        shutil.copyfileobj(src, dst)
                except OSError as exc:
                    result.update(success=False, gate_status="inconclusive", review_verdict="inconclusive",
                                  error=f"無法安全寫入 {destination}，{exc}")
                    result.pop("invalid_findings", None)
                    break
            return result

    def bounded_review(self, packet: BoundedPacket) -> Dict[str, object]:
        """Apply the same bounded policy to CLI and Python without leaking state."""
        reviewer = copy.copy(self)
        reviewer._base_warnings = list(self._base_warnings)
        reviewer.timeout = DEFAULT_BOUNDED_TIMEOUT if self._timeout_override is None else self._timeout_override
        reviewer.idle_timeout = DEFAULT_BOUNDED_IDLE_TIMEOUT if self._idle_override is None else self._idle_override
        reviewer.max_tool_calls = 0
        reviewer.ignore_user_config = True
        if self.max_tool_calls not in (None, 0):
            return reviewer._failure("bounded", "bounded-review enforces --max-tool-calls 0")
        if self.max_jsonl_bytes is None:
            reviewer.max_jsonl_bytes = 262144
        elif self.max_jsonl_bytes > 262144:
            return reviewer._failure("bounded", "bounded-review limits --max-jsonl-bytes to 262144")
        if self.preset not in {"standard", "deep"}:
            return reviewer._failure("bounded", "bounded-review supports only --preset standard or explicit --preset deep")
        conflicts = {
            "--model": self.explicit_model, "--reasoning-effort": self.explicit_effort,
            "--instructions": self.instructions, "--profile": self.profile,
            "--schema": self.schema_file, "--search": self.search, "--image": self.images,
            "--add-dir": self.add_dirs, "--scope-manifest": self.scope_manifest,
            "--review-range": self.review_range, "--full-context": not self.minimal_context,
            "--ignore-rules": self.ignore_rules, "--fast": self.fast, "--text": not self.json_output,
            "--skip-git-repo-check": self.skip_git_repo_check, "--persist-session": not self.ephemeral,
            "--long-context": self.long_context, "--context-window": self.context_window is not None,
            "--auto-compact-token-limit": self.auto_compact_token_limit is not None,
        }
        rejected = [name for name, value in conflicts.items() if value]
        if rejected:
            return reviewer._failure("bounded", "bounded-review cannot be combined with: " + ", ".join(rejected))
        try:
            packet = checked_packet(packet)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            return reviewer._failure("bounded", f"無效的限定審查資料，{exc}")
        if not self.allow_large_diff and (
            packet.metrics["files"] > self.max_changed_files or packet.metrics["lines"] > self.max_diff_lines
        ):
            return reviewer._failure("bounded", "Bounded packet exceeds the large-review threshold: "
                                     f"{packet.metrics['files']} files and {packet.metrics['lines']} lines")
        if packet.scope.get("recheck"):
            try:
                scratch = review_directory(Path(packet.repository))
                with tempfile.TemporaryDirectory(prefix="codex-recheck-", dir=scratch) as directory:
                    path = Path(directory) / "recheck.json"
                    schema = recheck_schema(BUNDLED_SCHEMA, packet.scope["recheck"]["ids"])
                    path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
                    return reviewer._run_bounded(packet, str(path))
            except OSError as exc:
                return reviewer._failure("bounded", str(exc))
        return reviewer._run_bounded(packet, str(BUNDLED_SCHEMA))

    def _run_bounded(self, packet: BoundedPacket, schema: str) -> Dict[str, object]:
        def attach_packet_metadata(result: Dict[str, object]) -> Dict[str, object]:
            result["scope"] = dict(packet.scope, repository=packet.repository)
            result["scope_fingerprint"] = packet.scope_fingerprint
            result["packet_sha256"] = packet.packet_sha256
            result["prompt_sha256"] = packet.prompt_sha256
            return result

        if self.cwd and self._inspector().root() != packet.repository:
            return attach_packet_metadata(
                self._failure(
                    "bounded", "Bounded packet repository does not match --cd"
                )
            )
        self.cwd = packet.repository
        original_schema = self.schema_file
        self.schema_file = schema
        preparation_error = self._prepare(native=False, failure_mode="bounded")
        self.schema_file = original_schema
        if preparation_error:
            return attach_packet_metadata(preparation_error)
        control_error = self._bounded_control_error()
        if control_error:
            return attach_packet_metadata(self._failure("bounded", control_error))
        schema_error = self._validate_schema(Path(schema))
        if schema_error:
            return attach_packet_metadata(self._failure("bounded", schema_error))
        inspector = self._inspector()
        self._resource_roots = [packet.repository]
        warnings = list(
            dict.fromkeys([*self._base_warnings, *inspector.environment_warnings])
        )
        spec = self._builder(schema_file=schema, no_tools=True).generic(packet.prompt)
        result = self._execute(
            spec,
            mode="bounded",
            scope_payload=dict(packet.scope, repository=packet.repository),
            packet=packet,
            warnings=warnings,
            structured=True,
            validate_bundled_shape=True,
            sensitive_values=(packet.prompt,),
        )
        return attach_packet_metadata(result)

    def _bounded_control_error(self) -> Optional[str]:
        """Check feature controls without starting a model or modifying config."""
        required = BOUNDED_DISABLED_FEATURES
        command = [self.binary.path, "--config", 'web_search="disabled"', "--config", "agents.enabled=false"]
        for feature in required:
            command.extend(["--disable", feature])
        command.extend(["features", "list"])
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8", timeout=10, check=False
            )
        except (OSError, UnicodeError, subprocess.SubprocessError):
            return "Could not verify required bounded-review tool controls"
        states = {}
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) >= 3:
                states[fields[0]] = fields[-1]
        if result.returncode != 0 or any(states.get(feature) != "false" for feature in required):
            return "Selected Codex CLI cannot disable required bounded-review tools"
        return None

    def run_review(
        self,
        prompt: str,
        reasoning_effort: Optional[str] = None,
        output_file: Optional[str] = None,
        sensitive_values: Sequence[str] = (),
    ) -> Dict[str, object]:
        preparation_error = self._prepare(
            native=False, effort_override=reasoning_effort
        )
        if preparation_error:
            return preparation_error
        scope = ReviewScope("custom")
        scope_payload, warnings, scope_error = self._scope_payload(scope)
        if scope_error or scope_payload is None:
            return self._failure(
                "generic", scope_error or "Could not resolve review scope", scope
            )
        full_prompt = f"{prompt}\n\nDefault review criteria:\n{DEFAULT_REVIEW_CRITERIA}"
        if scope_payload.get("resolved_value"):
            full_prompt += f"\nAuthoritative scope: review only git diff {scope_payload['resolved_value']}."
        if self._manifest_scopes:
            declared = "\n".join(
                f"- {entry.repo}: {entry.scope.prompt_instruction()}"
                for entry in self._manifest_scopes
            )
            full_prompt += (
                "\n\nAuthoritative review scope manifest:\n"
                f"{declared}\nDo not review changes outside these declared scopes."
            )
        if self.instructions:
            full_prompt += f"\n\nAdditional review instructions:\n{self.instructions}"
        spec = self._builder().generic(full_prompt)
        return self._execute(
            spec,
            mode="generic",
            scope_payload=scope_payload,
            warnings=warnings,
            output_file=output_file,
            structured=bool(self.schema_file),
            validate_bundled_shape=False,
            sensitive_values=(prompt, self.instructions, *sensitive_values),
        )

    def security_review(self, target: str) -> Dict[str, object]:
        return self.run_review(
            f"Perform a defensive security review of {target}. Report only confirmed, actionable issues with "
            "triggering conditions, trust-boundary impact, minimal file/line evidence, and defensive remediation. "
            "Check authorization, validation, tenant isolation, secrets, injection, unsafe deserialization, races, "
            "and abuse controls relevant to the changed code."
        )

    def performance_review(self, target: str) -> Dict[str, object]:
        return self.run_review(
            f"Review {target} for performance regressions. Trace plausible hot paths and report only issues with "
            "demonstrable workload impact, minimal file/line evidence, and a concrete verification or fix."
        )

    def architecture_review(self, target: str, context: str = "") -> Dict[str, object]:
        return self.run_review(
            f"Review the architecture of {target}. {context} Evaluate dependency direction, ownership, failure "
            "handling, compatibility, migration/rollback, observability, and public interfaces. Separate defects "
            "from optional future improvements.",
            sensitive_values=(context,),
        )

    def code_quality_review(self, target: str) -> Dict[str, object]:
        return self.run_review(
            f"Review {target} for actionable code-quality defects affecting correctness, maintainability, error "
            "handling, tests, or documentation. Ignore style-only preferences. Cite minimal file/line evidence."
        )

    def diff_review(
        self, base: str = "main", head: str = "HEAD", instructions: str = ""
    ) -> Dict[str, object]:
        if self.scope_manifest:
            return self._failure("generic", "diff cannot be combined with --scope-manifest")
        prompt = (
            f"Review only the git diff between {base} and {head}. Focus on regressions, compatibility, security, "
            "performance, error handling, and missing tests. Verify each finding was introduced by this diff."
        )
        if instructions:
            prompt += f"\n\nAdditional review instructions:\n{instructions}"
        return self.run_review(prompt, sensitive_values=(instructions,))

    def focused_review(
        self, target: str, focus_areas: Sequence[str]
    ) -> Dict[str, object]:
        areas = "\n".join(
            f"{index + 1}. {area}" for index, area in enumerate(focus_areas)
        )
        return self.run_review(
            f"Review {target} focusing only on these concerns:\n{areas}\n"
            "Ignore unrelated style issues and cite minimal file/line evidence.",
            sensitive_values=tuple(focus_areas),
        )

    def custom_review(self, prompt: str) -> Dict[str, object]:
        return self.run_review(prompt)


def run_doctor(
    *,
    codex_bin: Optional[str] = None,
    cwd: Optional[str] = None,
    strict_config: bool = False,
    profile: Optional[str] = None,
    update_check: Optional[bool] = None,
    force_update_check: bool = False,
    full_diagnostics: bool = False,
    diagnostic_timeout: int = DEFAULT_DIAGNOSTIC_TIMEOUT,
    model: Optional[str] = None,
    preset: str = DEFAULT_PRESET,
    effort: Optional[str] = None,
) -> Dict[str, object]:
    """Run explicit, non-inference health checks with the same selected binary."""
    if diagnostic_timeout <= 0:
        return error_result("doctor", "--diagnostic-timeout must be positive")
    binary, update_outcome = prepare_codex_binary(
        codex_bin,
        check_updates=update_check,
        force_update=force_update_check,
    )
    root = str(Path(cwd).expanduser().resolve()) if cwd else os.getcwd()
    checks: List[Dict[str, object]] = []
    warnings: List[str] = list(update_outcome.warnings)

    def add(name: str, status: str, detail: object) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    update_status = "warn" if update_outcome.error else "pass"
    if (
        not update_outcome.enabled
        or update_outcome.skipped_reason == "explicit binary override"
    ):
        update_status = "skip"
    add("update", update_status, update_outcome.to_dict())

    candidates = []
    inspected_paths = list(binary.inspections)
    if not inspected_paths:
        # An explicit pin bypasses discovery. Only compare non-Node alternatives.
        if binary.path:
            inspected_paths.append(binary)
        for path in CodexBinary._path_candidates("codex"):
            if path != binary.path and CodexBinary._classify_install_method(path) != INSTALL_NPM:
                inspected_paths.append(CodexBinary._inspect("codex", path, 10))
    for inspected in inspected_paths:
        candidates.append(
            {
                "path": inspected.path,
                "version": inspected.version_text,
                "install_method": inspected.install_method,
                "error": inspected.error,
            }
        )
    versions = {item.get("version") for item in candidates if item.get("version")}
    drift_status = "warn" if len(versions) > 1 else "pass"
    add(
        "binary_drift",
        drift_status,
        {"selected": binary.path, "path_candidates": candidates},
    )
    if drift_status == "warn":
        warnings.append(
            "Multiple Codex versions were found on PATH; the selected absolute binary is pinned for this run"
        )

    if not binary.path or binary.error:
        add("binary", "fail", binary.error or "Codex CLI not found")
    elif not binary.supported:
        add("binary", "fail", _version_failure(binary))
    else:
        add(
            "binary",
            "pass",
            {
                "path": binary.path,
                "version": binary.version_text,
                "install_method": binary.install_method,
            },
        )
        if binary.version and binary.version > COMPATIBILITY_CODEX_VERSION:
            warnings.append(
                f"Codex CLI {binary.version_text} is newer than compatibility baseline {format_version(COMPATIBILITY_CODEX_VERSION)}"
            )

    catalog = ModelCatalog(error="binary unavailable", source="unavailable")
    if binary.path and binary.supported:
        checks.extend(cli_health_checks(
            binary, profile=profile, strict_config=strict_config,
            full_diagnostics=full_diagnostics, diagnostic_timeout=diagnostic_timeout,
        ))

        catalog, catalog_warnings = load_catalog(binary)
        warnings.extend(catalog_warnings)
        add(
            "catalog",
            "pass" if catalog.models else "fail",
            {
                "source": catalog.source,
                "models": sorted(catalog.models),
                "error": catalog.error,
            },
        )
        try:
            selection = resolve_model_selection(preset, catalog, model, effort)
            add(
                f"preset_{preset}",
                "pass",
                {"model": selection.model, "effort": selection.effort},
            )
        except PresetResolutionError as exc:
            add(f"preset_{preset}", "fail", str(exc))

    schema_error = CodexReviewer._validate_schema(BUNDLED_SCHEMA)
    add(
        "schema",
        "fail" if schema_error else "pass",
        schema_error or str(BUNDLED_SCHEMA),
    )

    inspector = GitInspector(root)
    repository_error = inspector.validate_repository()
    warnings.extend(inspector.environment_warnings)
    sandbox_root = root
    temporary_repo: Optional[tempfile.TemporaryDirectory[str]] = None
    git_error = repository_error
    git_detail: Dict[str, object] = {
        "path": inspector.git_path,
        "cwd": root,
        "repository_error": repository_error,
    }
    if cwd is None and inspector.git_path:
        version_result = subprocess.run(
            [inspector.git_path, "--version"],
            capture_output=True,
            text=True, encoding="utf-8",
            timeout=15,
            check=False,
            env=developer_git_environment(inspector.git_path),
        )
        git_error = (
            None
            if version_result.returncode == 0
            else version_result.stderr.strip() or "Git version check failed"
        )
        git_detail["version"] = version_result.stdout.strip()
        if repository_error:
            temporary_repo = tempfile.TemporaryDirectory(
                prefix="codex-reviewer-doctor-"
            )
            sandbox_root = temporary_repo.name
            init_result = subprocess.run(
                [inspector.git_path, "-C", sandbox_root, "init", "-q"],
                capture_output=True,
                text=True, encoding="utf-8",
                timeout=15,
                check=False,
                env=developer_git_environment(inspector.git_path),
            )
            if init_result.returncode != 0:
                git_error = (
                    init_result.stderr.strip() or "Temporary Git repository init failed"
                )
            git_detail["sandbox_fixture"] = sandbox_root
    add(
        "git",
        "fail" if git_error else "pass",
        {**git_detail, "error": git_error},
    )

    if (
        sys.platform == "darwin"
        and binary.path
        and binary.supported
        and inspector.git_path
        and not git_error
    ):
        sandbox_results = []
        env = developer_git_environment(inspector.git_path)
        for git_args in (["status", "--short"], ["diff", "--stat"]):
            command = [
                binary.path,
                "sandbox",
                "-P",
                ":read-only",
                "-C",
                sandbox_root,
                inspector.git_path,
                *git_args,
            ]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True, encoding="utf-8",
                    timeout=30,
                    check=False,
                    env=env,
                )
                sandbox_results.append(
                    {
                        "command": "git " + " ".join(git_args),
                        "exit_code": result.returncode,
                        "stderr": result.stderr.strip(),
                    }
                )
            except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
                sandbox_results.append(
                    {
                        "command": "git " + " ".join(git_args),
                        "exit_code": None,
                        "stderr": str(exc),
                    }
                )
        sandbox_ok = all(item["exit_code"] == 0 for item in sandbox_results)
        add("macos_read_only_git", "pass" if sandbox_ok else "fail", sandbox_results)
    elif sys.platform == "darwin":
        add(
            "macos_read_only_git", "fail", "Binary or developer Git prerequisite failed"
        )
    else:
        add("macos_read_only_git", "skip", "macOS-only check")

    if temporary_repo is not None:
        temporary_repo.cleanup()

    failed = [check for check in checks if check["status"] == "fail"]
    incomplete = [check for check in checks if check["status"] == "incomplete"]
    rows = []
    for check in checks:
        rendered = json.dumps(check["detail"], ensure_ascii=False, sort_keys=True)
        if len(rendered) > 600:
            rendered = rendered[:597] + "..."
        rows.append(f"[{str(check['status']).upper()}] {check['name']}: {rendered}")
    final = "Codex Reviewer doctor\n" + "\n".join(rows)
    result = ReviewResult(
        success=not failed and not incomplete,
        mode="doctor",
        binary=binary.path,
        version=binary.version_string,
        scope={"kind": "doctor", "cwd": root},
        model=model or DEFAULT_MODEL,
        effort=effort or PRESET_EFFORTS.get(preset),
        warnings=list(dict.fromkeys(warnings)),
        final=final,
        error=(
            f"Doctor found {len(failed)} failing checks and {len(incomplete)} incomplete checks"
            if failed or incomplete else None
        ),
        timed_out=bool(incomplete),
        execution_status="timed_out" if incomplete else None,
    ).to_dict()
    result["install_method"] = binary.install_method
    result["update"] = update_outcome.to_dict()
    result["diagnostics"] = checks
    return result
