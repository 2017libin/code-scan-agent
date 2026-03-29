"""Shared serialization helpers for artifact data contracts."""

from __future__ import annotations

from dataclasses import MISSING, fields, is_dataclass
from pathlib import Path
from types import NoneType, UnionType
from typing import Any, Literal, TypeVar, Union, get_args, get_origin, get_type_hints

T = TypeVar("T", bound="ArtifactModel")


class ModelValidationError(ValueError):
    """Raised when a structured artifact payload is invalid."""


class ArtifactModel:
    """Base class for JSON-serializable artifact models."""

    def as_dict(self) -> dict[str, Any]:
        return _serialize_value(self)

    @classmethod
    def from_dict(cls: type[T], payload: dict[str, Any]) -> T:
        if not isinstance(payload, dict):
            raise ModelValidationError(f"{cls.__name__} payload must be a mapping")
        return _coerce_dataclass(cls, payload)


def serialize_artifact(value: Any) -> Any:
    """Convert a model or nested structure into JSON-safe data."""

    return _serialize_value(value)


def _serialize_value(value: Any) -> Any:
    if isinstance(value, ArtifactModel):
        return {field.name: _serialize_value(getattr(value, field.name)) for field in fields(value)}
    if is_dataclass(value):
        return {field.name: _serialize_value(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, tuple):
        return [_serialize_value(item) for item in value]
    if isinstance(value, list):
        return [_serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _serialize_value(item) for key, item in value.items()}
    return value


def _coerce_dataclass(cls: type[T], payload: dict[str, Any]) -> T:
    if not is_dataclass(cls):
        raise ModelValidationError(f"{cls.__name__} must be a dataclass")

    hints = get_type_hints(cls)
    kwargs: dict[str, Any] = {}
    for field in fields(cls):
        if field.name in payload:
            kwargs[field.name] = _coerce_value(payload[field.name], hints.get(field.name, Any))
            continue
        if field.default is MISSING and field.default_factory is MISSING:
            raise ModelValidationError(f"{cls.__name__}.{field.name} is required")
    return cls(**kwargs)


def _coerce_value(value: Any, annotation: Any) -> Any:
    if annotation in (Any, object):
        return value

    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin is Literal:
        if value not in args:
            raise ModelValidationError(f"expected one of {args}, got {value!r}")
        return value

    if origin in (list, tuple, set):
        if not isinstance(value, (list, tuple, set)):
            raise ModelValidationError(f"expected a sequence for {annotation!r}")
        item_type = args[0] if args else Any
        items = [_coerce_value(item, item_type) for item in value]
        if origin is tuple:
            return tuple(items)
        if origin is set:
            return set(items)
        return items

    if origin is dict:
        if not isinstance(value, dict):
            raise ModelValidationError(f"expected a mapping for {annotation!r}")
        key_type = args[0] if len(args) > 0 else Any
        value_type = args[1] if len(args) > 1 else Any
        return {
            _coerce_value(item_key, key_type): _coerce_value(item_value, value_type)
            for item_key, item_value in value.items()
        }

    if origin in (Union, UnionType):
        if value is None and NoneType in args:
            return None
        last_error: ModelValidationError | None = None
        for candidate in args:
            if candidate is NoneType:
                continue
            try:
                return _coerce_value(value, candidate)
            except ModelValidationError as exc:
                last_error = exc
        if last_error is not None:
            raise last_error
        return value

    if annotation is NoneType:
        if value is not None:
            raise ModelValidationError("expected None")
        return None

    if isinstance(annotation, type):
        if is_dataclass(annotation) and issubclass(annotation, ArtifactModel):
            if not isinstance(value, dict):
                raise ModelValidationError(f"expected a mapping for {annotation.__name__}")
            return annotation.from_dict(value)
        if annotation is Path:
            return Path(value)
        if annotation in (str, int, float):
            try:
                return annotation(value)
            except (TypeError, ValueError) as exc:
                raise ModelValidationError(str(exc)) from exc
        if annotation is bool:
            if isinstance(value, bool):
                return value
            raise ModelValidationError(f"expected bool, got {type(value).__name__}")

    return value
