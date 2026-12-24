"""Closed, offline validator for the specific schema subset used by Module API 1."""
import re


def matches(schema, value, defs=None):
    if defs is None:
        defs = schema.get("$defs", {})
    if "$ref" in schema:
        key = schema["$ref"]
        return key.startswith("#/$defs/") and matches(defs[key[8:]], value, defs)
    if "const" in schema:
        expected = schema["const"]
        return type(expected) is type(value) and value == expected
    if "enum" in schema:
        return value in schema["enum"]
    kind = schema.get("type")
    if kind == "object":
        props = schema["properties"]
        return (type(value) is dict and schema["additionalProperties"] is False
                and set(schema["required"]) <= value.keys() <= props.keys()
                and all(matches(props[k], v, defs) for k,v in value.items()))
    if kind == "string":
        return (type(value) is str and schema.get("minLength",0) <= len(value) <= schema.get("maxLength",16384)
                and re.fullmatch(schema["pattern"],value) is not None)
    if kind == "integer":
        return type(value) is int and schema["minimum"] <= value <= schema["maximum"]
    if kind == "array":
        return (type(value) is list and all(matches(schema["items"],x,defs) for x in value)
                and (not schema["uniqueItems"] or len(set(value)) == len(value))
                and all(any(matches(rule["contains"],x,defs) for x in value) for rule in schema["allOf"]))
    return False

