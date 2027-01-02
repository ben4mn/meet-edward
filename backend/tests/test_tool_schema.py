"""D9: a sanitised schema (``services/tool_schema``) keeps what the model needs."""

from __future__ import annotations

import pytest

from services.tool_schema import ensure_object_schema, sanitize_schema

pytestmark = pytest.mark.unit

def _obj(**props):
    return {"type": "object", "properties": props}


# ------------------------------------------------------------- schema --

def test_nested_enum_survives_but_the_root_enum_does_not():
    out = sanitize_schema({
        "type": "object",
        "enum": [{"a": 1}],
        "properties": {
            "at": {"type": "string", "enum": ["page", "display"]},
            "steps": {"type": "array", "items": {"type": "object", "properties": {
                "action": {"type": "string", "enum": ["click", "type", "key"]},
            }}},
        },
    })
    assert "enum" not in out
    assert out["properties"]["at"]["enum"] == ["page", "display"]
    assert out["properties"]["steps"]["items"]["properties"]["action"]["enum"] == ["click", "type", "key"]


def test_nested_const_survives():
    out = sanitize_schema(_obj(kind={"type": "string", "const": "mind"}))
    assert out["properties"]["kind"]["const"] == "mind"


def test_default_is_folded_into_the_description():
    out = sanitize_schema(_obj(
        limit={"type": "integer", "default": 10, "description": "How many rows."},
        mode={"type": "string", "default": "auto"},
        flag={"type": "boolean", "default": False, "description": "Also send it."},
        maybe={"type": "string", "default": None, "description": "Optional."},
    ))
    props = out["properties"]
    assert props["limit"]["description"] == "How many rows. Default: 10."
    assert props["mode"]["description"] == 'Default: "auto".'
    assert props["flag"]["description"] == "Also send it. Default: false."
    assert props["maybe"]["description"] == "Optional.", "a null default says nothing"
    assert all("default" not in p for p in props.values())


def test_pydantic_optional_keeps_its_description_and_null():
    out = sanitize_schema(_obj(before_rowid={
        "anyOf": [{"type": "integer"}, {"type": "null"}],
        "default": None,
        "description": "Only messages older than this row id.",
        "title": "Before Rowid",
    }))
    prop = out["properties"]["before_rowid"]
    assert prop["type"] == ["integer", "null"]
    assert prop["description"] == "Only messages older than this row id."
    assert "title" not in prop


def test_nullable_enum_accepts_null():
    out = sanitize_schema(_obj(urgency={
        "anyOf": [{"type": "string", "enum": ["normal", "high"]}, {"type": "null"}], "default": None,
    }))
    prop = out["properties"]["urgency"]
    assert prop["type"] == ["string", "null"]
    assert prop["enum"] == ["normal", "high", None]


def test_a_union_of_simple_types_becomes_a_type_list():
    out = sanitize_schema(_obj(
        when={"anyOf": [{"type": "string"}, {"type": "integer"}]},
        value={"anyOf": [{"type": "string"}, {"type": "number"}, {"type": "null"}], "description": "x"},
    ))
    assert out["properties"]["when"]["type"] == ["string", "integer"]
    assert out["properties"]["value"]["type"] == ["string", "number", "null"]
    assert out["properties"]["value"]["description"] == "x"


def test_a_union_of_complex_branches_is_kept_as_anyof_not_its_first_branch():
    out = sanitize_schema(_obj(target={
        "oneOf": [
            {"type": "string", "description": "a URL"},
            {"type": "object", "properties": {"tab_id": {"type": "integer"}}, "required": ["tab_id"]},
        ],
        "description": "What to open.",
    }))
    prop = out["properties"]["target"]
    assert "oneOf" not in prop
    assert [b.get("type") for b in prop["anyOf"]] == ["string", "object"]
    assert prop["anyOf"][1]["properties"]["tab_id"]["type"] == "integer"
    assert prop["description"] == "What to open."


def test_explicit_multi_type_lists_are_kept_whole():
    out = sanitize_schema(_obj(v={"type": ["string", "integer", "null"]}))
    assert out["properties"]["v"]["type"] == ["string", "integer", "null"]


def test_a_constraint_only_union_keeps_the_object_it_constrains():
    """MCP servers write "one of these is required" as a root anyOf of
    ``required`` lists; flattening to the first branch threw away every
    property."""
    out = sanitize_schema({
        "type": "object",
        "properties": {"id": {"type": "string"}, "name": {"type": "string"}},
        "anyOf": [{"required": ["id"]}, {"required": ["name"]}],
    })
    assert set(out["properties"]) == {"id", "name"}
    assert out["type"] == "object"


def test_root_union_still_collapses_to_an_object_schema():
    params = ensure_object_schema(sanitize_schema(
        {"anyOf": [_obj(a={"type": "string"}), _obj(b={"type": "integer"})]}))
    assert params["type"] == "object"
    assert "anyOf" not in params


def test_real_tool_schemas_still_convert():
    from langchain_core.utils.function_calling import convert_to_openai_tool
    from services.graph.tools import read_imessage_thread

    params = convert_to_openai_tool(read_imessage_thread)["function"]["parameters"]
    sanitized = sanitize_schema(params)
    assert sanitized["type"] == "object"
    assert "null" in sanitized["properties"]["before_rowid"]["type"]


def _refs(node):
    """Every ``$ref`` left anywhere in a schema."""
    if isinstance(node, dict):
        out = [node["$ref"]] if "$ref" in node else []
        for v in node.values():
            out += _refs(v)
        return out
    if isinstance(node, list):
        return [r for v in node for r in _refs(v)]
    return []


def test_local_refs_are_inlined_before_defs_are_dropped():
    """Pydantic writes a nested model as ``$defs`` + ``$ref``; the sanitizer
    drops ``$defs``, so the ``$ref`` must be resolved first — a dangling
    ``#/$defs/X`` with an empty object is what the model got for plan's
    items."""
    schema = {
        "type": "object",
        "properties": {"items": {"type": "array", "items": {"$ref": "#/$defs/Item"}}},
        "required": ["items"],
        "$defs": {"Item": {"type": "object", "title": "Item",
                           "properties": {"text": {"type": "string"},
                                          "status": {"enum": ["pending", "done"], "type": "string"}},
                           "required": ["text"]}},
    }
    out = sanitize_schema(schema)
    assert _refs(out) == []
    item = out["properties"]["items"]["items"]
    assert item["type"] == "object" and set(item["properties"]) == {"text", "status"}
    assert item["required"] == ["text"]
    assert item["properties"]["status"]["enum"] == ["pending", "done"]


def test_a_recursive_or_unresolvable_ref_never_dangles():
    schema = {"type": "object", "properties": {
        "node": {"$ref": "#/$defs/Node"}, "lost": {"$ref": "#/$defs/Nowhere", "description": "gone"}},
        "$defs": {"Node": {"type": "object", "properties": {"child": {"$ref": "#/$defs/Node"}}}}}
    out = sanitize_schema(schema)
    assert _refs(out) == []
    assert out["properties"]["node"]["type"] == "object"
    assert out["properties"]["lost"]["type"] == "object" and out["properties"]["lost"]["description"] == "gone"
