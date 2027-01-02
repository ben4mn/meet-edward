"""A tool's parameters as one JSON-Schema object the API accepts.

Pydantic and MCP servers write unions, ``$ref``s and nulls at places an
``input_schema`` may not have them; ``ChatClaude`` sends such a schema
through ``ensure_object_schema(sanitize_schema(...))``. Pure.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List


def _mark_nullable(schema: Any) -> Any:
    """Add "null" to a sanitized schema's type so the value may be omitted.

    Strict function-calling schemas have no notion of an optional property —
    every declared property must be supplied. The documented way to say "this
    may be absent" is a nullable type array, e.g. ["integer", "null"]. An
    enum gains ``None`` too, or null would still be outside it.
    """
    if not isinstance(schema, dict):
        return schema
    declared = schema.get("type")
    out = schema
    if isinstance(declared, str):
        if declared != "null":
            out = {**schema, "type": [declared, "null"]}
    elif isinstance(declared, list):
        if "null" not in declared:
            out = {**schema, "type": [*declared, "null"]}
    elif isinstance(schema.get("anyOf"), list):
        if not any(isinstance(b, dict) and b.get("type") == "null" for b in schema["anyOf"]):
            out = {**schema, "anyOf": [*schema["anyOf"], {"type": "null"}]}
        return out
    else:
        return schema
    if isinstance(out.get("enum"), list) and None not in out["enum"]:
        out = {**out, "enum": [*out["enum"], None]}
    return out


# Keys the API rejects or that only confuse the model.
_DROPPED_SCHEMA_KEYS = ("title", "$defs", "definitions", "examples", "not")
# Rejected at the root of a parameters schema, ordinary JSON Schema below it.
_ROOT_ONLY_DROPPED = ("enum", "const")
_UNION_KEYS = ("anyOf", "oneOf")
_SIMPLE_BRANCH_KEYS = {"type", "description", "format"}
_CONSTRAINT_ONLY_KEYS = {"required", "description", "title", "not"}
_MISSING = object()


def _sanitize_type(value: Any) -> Any:
    """``null``/None → "string" (as before); a type list keeps every member
    and its null (collapsing ["string", "integer"] to "string" hid a type)."""
    if value is None or value in ("None", "null"):
        return "string"
    if isinstance(value, list):
        has_null = any(t in (None, "null", "None") for t in value)
        types = list(dict.fromkeys(t for t in value if t and t not in ("null", "None")))
        if not types:
            types = ["string"]
        if has_null:
            types.append("null")
        return types[0] if len(types) == 1 else types
    return value


def _infer_type(result: Dict[str, Any]) -> str:
    """A schema without ``type``: say what its enum / items imply, else the
    old default of object."""
    values = result.get("enum") if isinstance(result.get("enum"), list) else (
        [result["const"]] if "const" in result else None)
    if values:
        vals = [v for v in values if v is not None]
        if vals and all(isinstance(v, bool) for v in vals):
            return "boolean"
        if vals and all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
            return "integer"
        if vals and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
            return "number"
        if vals and all(isinstance(v, str) for v in vals):
            return "string"
    if "items" in result:
        return "array"
    return "object"


def _fold_default(result: Dict[str, Any], default: Any) -> None:
    """``default`` is not sent (the old validator rejected it); say it in
    the description instead, so the model knows what omitting means."""
    if default is None:
        return
    try:
        rendered = json.dumps(default, ensure_ascii=False)
    except (TypeError, ValueError):
        rendered = str(default)
    description = str(result.get("description") or "").strip()
    if "Default:" in description:
        return
    note = f"Default: {rendered}."
    result["description"] = f"{description} {note}" if description else note


def _sanitize_keys(schema: Dict[str, Any], nested: bool) -> Dict[str, Any]:
    """Sanitize a schema's own keys (unions are the caller's). No type is
    invented here."""
    result: Dict[str, Any] = {}
    default: Any = _MISSING
    for k, v in schema.items():
        if k in _DROPPED_SCHEMA_KEYS or k in _UNION_KEYS or k == "allOf":
            continue
        if k == "default":
            default = v
            continue
        if k in _ROOT_ONLY_DROPPED and not nested:
            continue
        if k == "type":
            result["type"] = _sanitize_type(v)
        elif k == "properties" and isinstance(v, dict):
            result["properties"] = {pk: sanitize_schema(pv, _nested=True) for pk, pv in v.items()}
        elif k == "items" and isinstance(v, dict):
            result["items"] = sanitize_schema(v, _nested=True)
        else:
            result[k] = v
    if default is not _MISSING:
        _fold_default(result, default)
    return result


def _overlay(base: Dict[str, Any], siblings: Dict[str, Any], nested: bool) -> Dict[str, Any]:
    """Lay a union's sibling keys (description, default, …) over the
    union's result. Pydantic writes ``{"anyOf": [...], "description": ...}``
    with anyOf first; returning early from anyOf used to drop the
    description of every Optional parameter."""
    if not siblings:
        return base
    extra = _sanitize_keys(siblings, nested)
    out = dict(base)
    for k, v in extra.items():
        if k == "type" and ("type" in out or "anyOf" in out):
            continue
        if k == "properties" and isinstance(out.get("properties"), dict) and isinstance(v, dict):
            out["properties"] = {**out["properties"], **v}
        elif k == "required" and isinstance(out.get("required"), list) and isinstance(v, list):
            out["required"] = list(dict.fromkeys([*out["required"], *v]))
        else:
            out[k] = v
    return out


def _is_null_branch(sub: Any) -> bool:
    return isinstance(sub, dict) and (sub.get("type") == "null" or sub.get("type") == ["null"])


def _is_simple_branch(sub: Dict[str, Any]) -> bool:
    t = sub.get("type")
    typed = isinstance(t, str) or (isinstance(t, list) and all(isinstance(x, str) for x in t))
    return typed and set(sub) <= _SIMPLE_BRANCH_KEYS


def _sanitize_union(branches: List[Any], nested: bool) -> Dict[str, Any]:
    """``anyOf`` / ``oneOf`` → one schema, keeping what the branches say.

    The null member is kept as nullability: Optional[int] arrives as
    ``{"anyOf": [{"type": "integer"}, {"type": "null"}]}`` and dropping the
    null made the parameter non-nullable under strict function calling, so
    the model had to supply *something* — it picked 0, then -1. That
    silently broke read_imessage_thread (ROWID < 0) and search_inbox
    (category=0). See tests/test_schema_preserves_null.py.

    One non-null branch → that branch (nullable if a null was there).
    Nested, several simple branches → a type list; several complex ones →
    ``anyOf`` of them (``oneOf`` is not accepted, ``anyOf`` is). At the root
    the parameters must be one object, so the first branch wins there, as
    before.
    """
    has_null = any(_is_null_branch(b) for b in branches)
    non_null = [sanitize_schema(b, _nested=nested) for b in branches if not _is_null_branch(b)]
    if not non_null:
        return {"type": "null"}
    if len(non_null) == 1 or not nested:
        return _mark_nullable(non_null[0]) if has_null else non_null[0]
    if all(_is_simple_branch(b) for b in non_null):
        types: List[str] = []
        for b in non_null:
            t = b["type"]
            for x in (t if isinstance(t, list) else [t]):
                if x == "null":
                    has_null = True
                elif x not in types:
                    types.append(x)
        if has_null:
            types.append("null")
        return {"type": types[0] if len(types) == 1 else types}
    union = list(non_null)
    if has_null:
        union.append({"type": "null"})
    return {"anyOf": union}


def _has_ref(node: Any) -> bool:
    if isinstance(node, dict):
        return "$ref" in node or any(_has_ref(v) for v in node.values())
    if isinstance(node, list):
        return any(_has_ref(v) for v in node)
    return False


def _inline_refs(schema: Any) -> Any:
    """Resolve local ``$ref``s (``#/$defs/X``, ``#/definitions/X``) in place
    of the reference, before ``$defs`` is dropped. Pydantic writes a nested
    model (``plan(items: List[PlanItem])``) as ``$defs`` + ``$ref``; dropping
    the defs left ``{"$ref": "#/$defs/PlanItem"}`` dangling beside an empty
    object. A recursive or unresolvable reference
    becomes a plain object; the reference's own siblings (description …)
    are kept. Pure."""
    if not isinstance(schema, dict) or not _has_ref(schema):
        return schema
    defs: Dict[str, Any] = {}
    for key in ("$defs", "definitions"):
        table = schema.get(key)
        if isinstance(table, dict):
            for name, sub in table.items():
                defs.setdefault(f"#/{key}/{name}", sub)

    def walk(node: Any, seen: frozenset) -> Any:
        if isinstance(node, list):
            return [walk(v, seen) for v in node]
        if not isinstance(node, dict):
            return node
        ref = node.get("$ref")
        if isinstance(ref, str):
            siblings = {k: walk(v, seen) for k, v in node.items() if k != "$ref"}
            target = defs.get(ref)
            resolved = walk(target, seen | {ref}) if target is not None and ref not in seen else {"type": "object"}
            if not isinstance(resolved, dict):
                return resolved
            return {**resolved, **siblings}
        return {k: (v if k in ("$defs", "definitions") else walk(v, seen)) for k, v in node.items()}

    return walk(schema, frozenset())


def sanitize_schema(schema: Any, _nested: bool = False) -> Any:
    """Recursively sanitize a tool's JSON schema.

    - Local ``$ref``s are inlined first (``_inline_refs``), so dropping
      ``$defs`` never leaves a reference dangling
    - type: null or type: None → type: "string"
    - Missing 'type' → inferred from enum/const/items, else "object"
    - Drops 'title', '$defs', 'definitions', 'examples', 'not'; folds
      'default' into the description
    - At the root only (the parameters object): drops 'enum' / 'const' and
      collapses a union to its first branch: the parameters are one object.
      Nested, enums, consts and unions survive (2026-09-24: the model
      guessed values, and each wrong guess was a new argument set, so the
      tool loop's breaker never fired).
    """
    if schema is None:
        return {"type": "object", "properties": {}}
    if not isinstance(schema, dict):
        return schema
    if not _nested:
        schema = _inline_refs(schema)

    all_of = schema.get("allOf")
    if isinstance(all_of, list) and all_of:
        siblings = {k: v for k, v in schema.items() if k != "allOf"}
        if len(all_of) == 1:
            # Flatten single-element allOf (common pydantic pattern)
            base = sanitize_schema(all_of[0], _nested=_nested)
        else:
            # Multi-element allOf: merge all sub-schemas into one object
            base = {"type": "object", "properties": {}, "required": []}
            for sub in all_of:
                s = sanitize_schema(sub, _nested=_nested)
                base["properties"].update(s.get("properties", {}))
                base["required"].extend(s.get("required", []))
            if not base["required"]:
                del base["required"]
        return _overlay(base, siblings, _nested)

    for union_key in _UNION_KEYS:
        branches = schema.get(union_key)
        if not (isinstance(branches, list) and branches):
            continue
        siblings = {k: v for k, v in schema.items() if k not in _UNION_KEYS}
        if all(isinstance(b, dict) and set(b) <= _CONSTRAINT_ONLY_KEYS for b in branches):
            # "One of these is required" (MCP servers write this at the
            # root): a constraint on the schema beside it, not a type.
            # Flattening to the first branch threw away every property.
            return sanitize_schema(siblings, _nested=_nested)
        return _overlay(_sanitize_union(branches, _nested), siblings, _nested)

    result = _sanitize_keys(schema, _nested)
    # Ensure schemas have a type
    if "type" not in result:
        result["type"] = _infer_type(result)
    if result.get("type") == "object" and "properties" not in result:
        result["properties"] = {}

    return result


def ensure_object_schema(schema: dict) -> dict:
    """Ensure a function parameters schema is type: object (an API requirement).

    If sanitization produced a non-object type (e.g. from flattening anyOf),
    wrap it in an object with a single 'input' property.
    """
    if schema.get("type") != "object":
        return {
            "type": "object",
            "properties": {"input": schema},
            "required": [],
        }
    if "properties" not in schema:
        schema["properties"] = {}
    return schema
