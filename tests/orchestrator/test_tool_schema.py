"""The schemas of the tools as a real model receives them."""

from typing import Any

import pytest

from app.orchestrator.llm import FlatOptionalSchema, build_model
from tests.orchestrator.test_llm import settings


def flat(schema: dict[str, Any]) -> dict[str, Any]:
    return FlatOptionalSchema(schema).walk()


def test_an_optional_argument_becomes_its_plain_type() -> None:
    nullable = {"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}]}
    schema = {
        "type": "object",
        "properties": {"specs": {**nullable, "default": None, "description": "Specs"}},
    }

    assert flat(schema)["properties"] == {
        "specs": {"type": "array", "items": {"type": "string"}, "description": "Specs"}
    }


@pytest.mark.parametrize(
    "schema",
    [
        {"anyOf": [{"type": "string"}, {"type": "integer"}]},
        {"anyOf": [{"type": "string"}, {"type": "integer"}, {"type": "null"}]},
        {"type": "string", "default": "x"},
    ],
)
def test_other_schemas_stay(schema: dict[str, Any]) -> None:
    assert flat(schema) == schema


def test_the_model_uses_the_flat_schemas() -> None:
    assert build_model(settings()).profile.get("json_schema_transformer") is FlatOptionalSchema
