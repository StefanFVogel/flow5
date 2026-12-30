"""Plane polar cases as create_polar takes them: a polar type plus the fields of its case class (#36).

The tool schema carries only a short field list generated from the case classes; the full JSON schema of a
type is a resource. Validation uses the case classes themselves, so there is no second schema source.
"""

import dataclasses
import json
import typing
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated

import pydantic

from flow5.case import POLAR_CASES, PolarCase, PolarCaseOptions

POLAR_SCHEMA_URI = "flow5://schemas/polar/{polar_type}"
POLAR_TYPES = tuple(POLAR_CASES)
TYPE_FIELD = "type"
NAME_FIELD = "name"
REQUIRED_MARK = "*"
FIELD_PATH = "polar"

_POLAR_CASE = pydantic.TypeAdapter[PolarCase](Annotated[PolarCase, pydantic.Field(discriminator=TYPE_FIELD)])


def polar_case(polar_type: str, fields: Mapping[str, object]) -> PolarCase:
    """The validated case of ``polar_type`` from its ``fields``; a ``type`` field must agree with ``polar_type``.

    Raises:
        ValueError: Unknown type or invalid fields, one ``polar.<field>: <message>`` per error.
    """
    _check_type(polar_type)
    given = fields.get(TYPE_FIELD, polar_type)
    if given != polar_type:
        raise ValueError(f"{FIELD_PATH}.{TYPE_FIELD}: {given!r} contradicts polar_type {polar_type!r}")
    try:
        return _POLAR_CASE.validate_python({**fields, TYPE_FIELD: polar_type})
    except pydantic.ValidationError as error:
        raise ValueError(_messages(error)) from error


def polar_schema_json(polar_type: str) -> str:
    """The full JSON schema of the case class of ``polar_type``."""
    _check_type(polar_type)
    return json.dumps(pydantic.TypeAdapter(POLAR_CASES[polar_type]).json_schema())


def polar_fields_description() -> str:
    """Field list of every polar type for the tool schema: required fields marked, enum values and units given."""
    types = "; ".join(f"{kind}: {_class_summary(cls)}" for kind, cls in POLAR_CASES.items())
    shared = _field_list(PolarCaseOptions, exclude=(NAME_FIELD,))
    return (
        f"Fields of the polar_type case ({REQUIRED_MARK} required), all types: {NAME_FIELD}{REQUIRED_MARK}. {types}. "
        f"Options of all types but xml: {shared}. Full JSON schema: resource {POLAR_SCHEMA_URI}."
    )


def _check_type(polar_type: str) -> None:
    if polar_type not in POLAR_CASES:
        raise ValueError(f"polar_type must be one of {', '.join(POLAR_TYPES)} (got {polar_type!r})")


def _messages(error: pydantic.ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in (FIELD_PATH, *detail['loc'][1:]))}: {detail['msg']}"
        for detail in error.errors(include_url=False)
    )


def _class_summary(cls: type) -> str:
    own = (NAME_FIELD, TYPE_FIELD, *(f.name for f in dataclasses.fields(PolarCaseOptions)))
    summary = _field_list(cls, exclude=own) or "-"
    return f"{summary} ({_first_line(cls.__doc__)})"


def _field_list(cls: type, exclude: tuple[str, ...]) -> str:
    hints = typing.get_type_hints(cls)
    return ", ".join(_field_summary(f, hints[f.name]) for f in dataclasses.fields(cls) if f.name not in exclude)


def _field_summary(field: dataclasses.Field[object], hint: object) -> str:
    required = field.default is dataclasses.MISSING and field.default_factory is dataclasses.MISSING
    return f"{field.name}{REQUIRED_MARK if required else ''}{_type_details(hint)}"


def _type_details(hint: object) -> str:
    classes = [member for member in typing.get_args(hint) or (hint,) if isinstance(member, type)]
    return "".join(_class_details(cls) for cls in classes)


def _class_details(cls: type) -> str:
    if issubclass(cls, StrEnum):
        return f" ({'|'.join(cls)})"
    if dataclasses.is_dataclass(cls):
        return f" {{{_field_list(cls, exclude=())}}}"
    return ""


def _first_line(doc: str | None) -> str:
    return (doc or "").strip().splitlines()[0].rstrip(".").replace("``", "")
