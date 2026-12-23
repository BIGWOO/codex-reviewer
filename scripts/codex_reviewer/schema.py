"""Offline validation of bundled and caller-supplied review formats."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping


PRIORITY_LABELS = ("立即處理", "重要", "建議修正", "小問題")


def _valid_priority(value):
    return type(value) is int and 0 <= value < len(PRIORITY_LABELS)


class SchemaValidationError(ValueError):
    pass


def _pointer(parts) -> str:
    return "/" + "/".join(
        str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def _subschemas(schema):
    """Visit schema positions, never data stored in const/default/enum/examples."""
    if not isinstance(schema, Mapping):
        return
    yield schema
    for key in (
        "properties", "patternProperties", "$defs", "definitions",
        "dependentSchemas", "dependencies",
    ):
        children = schema.get(key)
        if isinstance(children, Mapping):
            for child in children.values():
                yield from _subschemas(child)
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        children = schema.get(key)
        if isinstance(children, list):
            for child in children:
                yield from _subschemas(child)
    for key in (
        "items", "additionalItems", "contains", "additionalProperties",
        "unevaluatedProperties", "unevaluatedItems", "propertyNames",
        "not", "if", "then", "else", "contentSchema",
    ):
        child = schema.get(key)
        for item in (child if isinstance(child, list) else [child]):
            yield from _subschemas(item)


def load_validator(path: Path):
    # Lazy imports keep the default reviewer free of optional dependencies.
    try:
        from jsonschema import Draft202012Validator, validators
        from referencing import Registry, Resource
        from referencing.jsonschema import DRAFT202012, specification_with
    except ImportError as exc:
        raise SchemaValidationError(
            "Custom --schema requires jsonschema; install requirements-schema.txt in your Python environment"
        ) from exc
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise SchemaValidationError("Could not read custom JSON Schema") from exc
    if not isinstance(payload, dict) or payload.get("type") != "object":
        raise SchemaValidationError("Custom JSON Schema must describe an object")
    try:
        cls = (
            validators.validator_for(payload, default=None)
            if "$schema" in payload else Draft202012Validator
        )
        if cls is None:
            raise SchemaValidationError("Unsupported JSON Schema dialect")
        cls.check_schema(payload)
        def check_rules(contents):
            for schema in _subschemas(contents):
                if "$schema" in schema and validators.validator_for(schema, default=None) is None:
                    raise SchemaValidationError("Unsupported JSON Schema dialect")
                for key in ("$ref", "$dynamicRef", "$recursiveRef"):
                    if key in schema and (
                        not isinstance(schema[key], str) or not schema[key].startswith("#")
                    ):
                        raise SchemaValidationError(
                            "Custom JSON Schema references must stay inside the document"
                        )

        check_rules(payload)
        resource = Resource.from_contents(payload, default_specification=DRAFT202012)
        uri = resource.id() or "urn:codex-reviewer:schema"
        registry = Registry().with_resource(uri, resource)

        # Use each subresource's resolver so local IDs and anchors retain scope.
        visited = set()

        def check_references(current, resolver, inherited_cls=cls, *, enter=True):
            contents = current.contents
            current_cls = validators.validator_for(contents, default=inherited_cls)
            key = (id(contents), current_cls)
            if key in visited:
                return
            visited.add(key)
            current_cls.check_schema(contents)
            check_rules(contents)
            if enter:
                resolver = resolver.in_subresource(current)
            if isinstance(contents, Mapping):
                for key in ("$ref", "$dynamicRef", "$recursiveRef"):
                    if key in contents:
                        resolved = resolver.lookup(contents[key])
                        dialect = current_cls.META_SCHEMA.get("$id") or current_cls.META_SCHEMA["id"]
                        target = Resource.from_contents(
                            resolved.contents, default_specification=specification_with(dialect)
                        )
                        # lookup already supplies the target's resolver scope.
                        check_references(target, resolved.resolver, current_cls, enter=False)
            for child in current.subresources():
                check_references(child, resolver, current_cls)

        check_references(resource, registry.resolver(uri))
        return cls(payload, registry=registry)
    except SchemaValidationError:
        raise
    except Exception as exc:
        # Library exception messages may contain schema or instance contents.
        location = _pointer(getattr(exc, "absolute_schema_path", ()))
        raise SchemaValidationError(f"Invalid custom JSON Schema at {location}") from exc


def result_error(validator, payload: object):
    try:
        error = next(validator.iter_errors(payload), None)
        if error is not None:
            return f"Custom schema validation failed at {_pointer(error.absolute_path)} (rule: {error.validator})"
    except Exception:
        return "Custom schema validation could not resolve the supplied rules"
    return None


def bundled_error(payload: object, *, recheck=False, invalid=None) -> str | None:
    if not isinstance(payload, Mapping):
        return "Structured review final result is not a JSON object"
    required = {
        "findings",
        "evidence_gaps",
        "overall_correctness",
        "overall_explanation",
        "overall_confidence_score",
    }
    missing = sorted(required - set(payload))
    if missing:
        return f"Structured review final result is missing required fields: {', '.join(missing)}"
    extras = sorted(set(payload) - required - ({"recheck_results"} if recheck else set()))
    if extras:
        return f"Structured review final result has unsupported fields: {', '.join(extras)}"
    findings = payload.get("findings")
    if not isinstance(findings, list):
        return "Structured review findings must be an array"
    if not isinstance(payload.get("overall_correctness"), str) or payload["overall_correctness"] not in {
        "patch is correct",
        "patch is incorrect",
        "inconclusive",
    }:
        return "Structured review overall_correctness is invalid"
    gaps = payload["evidence_gaps"]
    if not isinstance(gaps, list) or not all(isinstance(g, str) and g.strip() for g in gaps):
        return "Structured review evidence_gaps must be an array of nonempty strings"
    if payload["overall_correctness"] == "inconclusive" and not gaps:
        return "Inconclusive review requires a specific evidence gap"
    if not isinstance(payload.get("overall_explanation"), str) or not payload["overall_explanation"].strip():
        return "Structured review overall_explanation must be a string"
    overall_confidence = payload.get("overall_confidence_score")
    if (
        isinstance(overall_confidence, bool)
        or not isinstance(overall_confidence, (int, float))
        or not 0 <= overall_confidence <= 1
    ):
        return "Structured review overall_confidence_score must be between 0 and 1"

    for index, finding in enumerate(findings):
        error = _finding_error(finding, index)
        if error:
            if invalid is None:
                return error
            invalid[str(index)] = error
    return None


def _finding_error(finding, index):
    finding_fields = {
        "title",
        "body", "recommendation", "verification", "example", "evidence",
        "confidence_score",
        "priority",
        "code_location",
    }
    label = f"Structured review finding {index}"
    if not isinstance(finding, Mapping):
        return f"{label} must be an object"
    if set(finding) != finding_fields:
        return f"{label} fields do not match the bundled schema"
    priority = finding.get("priority")
    if not _valid_priority(priority):
        return f"{label} priority must be an integer from 0 to 3"
    title = finding.get("title")
    if (
        not isinstance(title, str)
        or not title[4:].strip()
        or len(title) > 80
        or not title.startswith(f"[P{priority}]")
    ):
        return f"{label} title must be <=80 characters and begin with [P{priority}]"
    for field in ("body", "recommendation", "verification", "example", "evidence"):
        if not isinstance(finding[field], str) or not finding[field].strip():
            return f"{label} {field} must be a nonempty string"
    confidence = finding.get("confidence_score")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not 0 <= confidence <= 1
    ):
        return f"{label} confidence_score must be between 0 and 1"
    location = finding.get("code_location")
    if not isinstance(location, Mapping) or set(location) != {
        "absolute_file_path",
        "line_range",
    }:
        return f"{label} code_location is invalid"
    file_path = location.get("absolute_file_path")
    if (
        not isinstance(file_path, str)
        or not file_path or "\x00" in file_path
        or not Path(file_path).is_absolute()
    ):
        return f"{label} absolute_file_path must be absolute"
    line_range = location.get("line_range")
    if not isinstance(line_range, Mapping) or set(line_range) != {"start", "end"}:
        return f"{label} line_range is invalid"
    start = line_range.get("start")
    end = line_range.get("end")
    if (
        isinstance(start, bool)
        or isinstance(end, bool)
        or not isinstance(start, int)
        or not isinstance(end, int)
        or start < 1
        or end < start
    ):
        return f"{label} line_range must be positive and ordered"
    return None


def recheck_schema(original: Path, ids):
    schema = json.loads(original.read_text(encoding="utf-8"))
    fields = {
        "id": {"type": "string", "enum": ids},
        "status": {"type": "string", "enum": ["resolved", "unresolved", "insufficient_evidence"]},
        "reason": {"type": "string", "minLength": 1},
        "finding": {"type": "integer", "minimum": 0,
                    "description": "仍有問題時填 findings 中從 1 開始的序號，其他情況填 0。"},
    }
    schema["required"].append("recheck_results")
    schema["properties"]["recheck_results"] = {
        "type": "array",
        "items": {"type": "object", "properties": fields, "required": list(fields),
                  "additionalProperties": False},
    }
    return schema


def finding_ref(key, priority):
    if priority is None:
        return f"{key}（原等級未記錄）"
    return f"{key}（P{priority} {PRIORITY_LABELS[priority]}）"


def recheck_outcomes(scope, payload, locations):
    """Keep every original ID visible, including omissions and ambiguous replies."""
    if not scope.get("recheck"):
        return [], []
    ids = scope["recheck"]["ids"]
    priorities = scope["recheck"].get("priorities", {})
    if not isinstance(priorities, dict) or not all(map(_valid_priority, priorities.values())):
        raise ValueError("複查的原始優先等級無效")
    replies = payload.get("recheck_results", [])
    gaps, outcomes = [], []
    grouped = {key: [] for key in ids}
    if not isinstance(replies, list):
        replies = []
    for row in replies:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or row["id"] not in grouped):
            gaps.append("複查包含無法對應的編號，請核對原始回覆。")
            continue
        grouped[row["id"]].append(row)
    for key, matches in grouped.items():
        row = matches[0] if len(matches) == 1 else {}
        number, status, reason = row.get("finding"), row.get("status"), row.get("reason")
        valid = (set(row) == {"id", "finding", "status", "reason"}
                 and isinstance(reason, str) and reason.strip() and type(number) is int)
        if valid and status == "unresolved":
            valid = (0 < number <= len(locations) and locations[number - 1] is not None
                     and sum(isinstance(r, dict) and r.get("finding") == number for r in replies) == 1)
        else:
            valid = valid and status in ("resolved", "insufficient_evidence") and number == 0
        if not valid:
            row = dict(id=key, status="insufficient_evidence", finding=0,
                       reason="沒有唯一且可核對的逐項結論。")
        if row["status"] == "insufficient_evidence":
            gaps.append(f"{finding_ref(key, priorities.get(key))} 需要證據，{row['reason']}")
        outcomes.append(row)
    return outcomes, gaps
