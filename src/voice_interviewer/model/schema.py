"""The JSON schema sent to a provider for structured output. It needs no provider SDK, so the fake can use it too."""

from typing import Any

from pydantic import BaseModel


def strict_schema(output_type: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema of a pydantic model, reduced to what strict structured output accepts.

    Limits such as lengths, patterns and ranges are dropped; `parse_reply` still
    enforces them. A type whose shape cannot be expressed raises TypeError.
    """
    unsupported = TypeError(f"{output_type.__name__} cannot be used for structured output: unsupported shape")
    root = output_type.model_json_schema()
    definitions = root.get("$defs", {})
    inlining: list[str] = []

    def convert(node: dict[str, Any]) -> dict[str, Any]:
        described = {"description": node["description"]} if "description" in node else {}
        if "$ref" in node:
            if not described and node is not root:
                return {"$ref": node["$ref"]}
            # Strict mode allows nothing beside $ref, so put the definition here.
            name = node["$ref"].removeprefix("#/$defs/")
            if name in inlining:  # A type put inside itself would never end.
                raise unsupported
            inlining.append(name)
            result = convert(definitions[name] | described)
            inlining.pop()
            return result
        if options := node.get("anyOf") or node.get("oneOf"):
            return {"anyOf": [convert(option) for option in options]} | described
        if "const" in node:
            node = node | {"enum": [node["const"]]}
        kind = node.get("type")
        result = {key: node[key] for key in ("type", "enum") if key in node} | described
        if kind == "object" and node.get("additionalProperties", False) is False:
            properties = {name: convert(child) for name, child in node.get("properties", {}).items()}
            return result | {"properties": properties, "required": list(properties), "additionalProperties": False}
        if kind == "array" and "items" in node:
            return result | {"items": convert(node["items"])}
        if kind in ("string", "integer", "number", "boolean", "null") or "enum" in node:
            return result
        raise unsupported

    schema = convert(root)
    if schema.get("type") != "object":
        raise unsupported
    if definitions:
        schema["$defs"] = {name: convert(definition) for name, definition in definitions.items()}
    return schema
