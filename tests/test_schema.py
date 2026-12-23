import pytest
from schema_types import UNSUPPORTED, Tree

from voice_interviewer.model.schema import strict_schema
from voice_interviewer.plan import InterviewPlan
from voice_interviewer.planning import DraftPlan


def every_schema(node):
    """Every JSON schema inside `node`, skipping the maps from names to schemas."""
    yield node
    for name in ("properties", "$defs"):
        for child in node.get(name, {}).values():
            yield from every_schema(child)
    for child in [*node.get("anyOf", []), *([node["items"]] if "items" in node else [])]:
        yield from every_schema(child)


@pytest.mark.parametrize("output_type", [Tree, InterviewPlan, DraftPlan])
def test_strict_schema_follows_the_strict_rules(output_type):
    schema = strict_schema(output_type)
    allowed = {"type", "properties", "required", "additionalProperties", "items", "anyOf", "enum", "$ref", "$defs", "description"}

    assert schema["type"] == "object"
    for node in every_schema(schema):
        assert set(node) <= allowed
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])
        if "$ref" in node:
            assert set(node) == {"$ref"}
            assert node["$ref"].removeprefix("#/$defs/") in schema["$defs"]


def test_strict_schema_keeps_names_choices_and_descriptions():
    schema = strict_schema(Tree)
    main = schema["properties"]["main"]

    assert main["description"] == "The main leaf."
    assert list(main["properties"]) == ["title", "kind", "size"]
    assert schema["$defs"]["Kind"]["enum"] == ["a", "b"]
    assert schema["$defs"]["Cat"]["properties"]["type"]["enum"] == ["cat"]
    assert len(schema["properties"]["pet"]["anyOf"]) == 2


@pytest.mark.parametrize("output_type", UNSUPPORTED)
def test_type_that_strict_mode_cannot_express_raises_the_documented_error(output_type):
    with pytest.raises(TypeError, match=f"{output_type.__name__} cannot be used for structured output"):
        strict_schema(output_type)
