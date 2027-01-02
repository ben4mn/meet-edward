"""Tool schemas keep an explicit null."""

from __future__ import annotations

from services.tool_schema import sanitize_schema


def _types(schema: dict) -> object:
    return schema.get("type")


class TestOptionalStaysNullable:
    def test_anyof_int_or_null_keeps_null(self):
        out = sanitize_schema(
            {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": None}
        )
        assert _types(out) == ["integer", "null"]

    def test_anyof_string_or_null_keeps_null(self):
        out = sanitize_schema({"anyOf": [{"type": "string"}, {"type": "null"}]})
        assert _types(out) == ["string", "null"]

    def test_oneof_is_handled_the_same_way(self):
        out = sanitize_schema({"oneOf": [{"type": "boolean"}, {"type": "null"}]})
        assert _types(out) == ["boolean", "null"]

    def test_explicit_type_list_with_null_is_preserved(self):
        # The other spelling of the same idea — must not collapse either.
        out = sanitize_schema({"type": ["integer", "null"]})
        assert _types(out) == ["integer", "null"]

    def test_non_nullable_anyof_is_left_alone(self):
        # No null member -> nothing to preserve, still collapses to one type.
        out = sanitize_schema({"anyOf": [{"type": "integer"}, {"type": "string"}]})
        assert _types(out) == "integer"

    def test_plain_type_is_untouched(self):
        assert _types(sanitize_schema({"type": "string"})) == "string"

    def test_nested_property_keeps_null(self):
        out = sanitize_schema(
            {
                "type": "object",
                "properties": {
                    "before_rowid": {
                        "anyOf": [{"type": "integer"}, {"type": "null"}],
                        "default": None,
                    },
                    "chat_identifier": {"type": "string"},
                },
            }
        )
        assert _types(out["properties"]["before_rowid"]) == ["integer", "null"]
        assert _types(out["properties"]["chat_identifier"]) == "string"


class TestRealToolSchemas:
    """End-to-end: the two tools whose failures started this investigation."""

    def test_read_imessage_thread_before_rowid_is_nullable(self):
        from langchain_core.utils.function_calling import convert_to_openai_tool
        from services.graph.tools import read_imessage_thread

        params = convert_to_openai_tool(read_imessage_thread)["function"]["parameters"]
        sanitized = sanitize_schema(params)
        assert "null" in _types(sanitized["properties"]["before_rowid"])

    def test_a_real_optional_argument_is_nullable(self):
        """search_inbox (whose category=0 started this) was deleted on
        2026-10-11; another real Optional argument keeps the end-to-end
        check."""
        from langchain_core.utils.function_calling import convert_to_openai_tool
        from services.graph.tools import read_imessage_thread

        params = convert_to_openai_tool(read_imessage_thread)["function"]["parameters"]
        sanitized = sanitize_schema(params)
        assert "null" in _types(sanitized["properties"]["before_rowid"])
