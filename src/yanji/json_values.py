"""Lossless JSON for records, with an explicit boundary to historical v1 values."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import math

from veritrail.canonical import sha256_bytes, sha256_json as legacy_digest


class PrecisionLoss(ValueError):
    """The v1 spelling of this value would describe a different number."""

    def __init__(self, pointer):
        self.pointer = pointer
        self.location = json.dumps(pointer, ensure_ascii=False)[1:-1] or "(root)"
        super().__init__(f"Cannot preserve the decimal at {self.location} in the v1 record")


def _number(text):
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal") from exc
    # Keep the existing overflow limit. Never use the float as the value.
    if not number.is_finite() or not math.isfinite(float(number)):
        raise ValueError("Nonfinite number or numeric overflow")
    return number


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def has_decimal(value):
    if isinstance(value, dict):
        return any(has_decimal(v) for v in value.values())
    if isinstance(value, list):
        return any(has_decimal(v) for v in value)
    return isinstance(value, Decimal)


def as_legacy(value, pointer=""):
    """Allow v1 consumers to see only values their serializer can represent."""
    if isinstance(value, Decimal):
        rounded = float(value)
        if not math.isfinite(rounded) or Decimal(repr(rounded)) != value:
            raise PrecisionLoss(pointer)
        return rounded
    if isinstance(value, list):
        return [as_legacy(v, f"{pointer}/{i}") for i, v in enumerate(value)]
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise ValueError("JSON object keys must be strings")
        return {k: as_legacy(v, pointer + "/" + k.replace("~", "~0").replace("/", "~1"))
                for k, v in value.items()}
    return value


def loads(text, *, legacy=False):
    """Read decimals before any rounding. Legacy consumers require a lossless round trip."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    else:
        text.encode("utf-8")  # Text supplied directly may contain an unpaired surrogate.
    value = json.loads(text, object_pairs_hook=_unique, parse_float=_number, parse_constant=_number)
    # Check escaped unpaired surrogates, including in keys, before interpreting fields.
    if "\\u" in text:
        dumps(value).encode("utf-8")
    return as_legacy(value) if legacy else value


def legacy_object(raw):
    value = loads(raw, legacy=True)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _token(number):
    """Write a decimal without rounding to the active Decimal context."""
    if not number.is_finite() or not math.isfinite(float(number)):
        raise ValueError("Nonfinite number or numeric overflow")
    sign, digits, exponent = number.as_tuple()
    prefix = "-" if sign else ""
    if number.is_zero():
        return prefix + "0.0"
    coeff = "".join(map(str, digits)).rstrip("0")
    point = len(digits) + exponent
    # Use the familiar decimal point range of v1. Never expand a huge exponent.
    if point < -3 or point > 16:
        tail = "." + coeff[1:] if len(coeff) > 1 else ""
        return prefix + coeff[0] + tail + f"e{point - 1:+03d}"
    if point <= 0:
        return prefix + "0." + "0" * (-point) + coeff
    if point >= len(coeff):
        return prefix + coeff.ljust(point, "0") + ".0"
    return prefix + coeff[:point] + "." + coeff[point:]


def dumps(value, *, indent=None, ensure_ascii=False, sort_keys=False, compact=False, exact=False):
    """Keep decimals as JSON numbers. Exact message writers must start with the original values."""
    colon = ":" if compact else ": "
    comma = "," if compact or indent is not None else ", "
    if not exact:
        try:
            return json.dumps(value, indent=indent, ensure_ascii=ensure_ascii, allow_nan=False,
                              sort_keys=sort_keys, separators=(comma, colon))
        except TypeError:
            pass  # The standard encoder cannot emit Decimal as a JSON number.

    def line(depth):
        return "" if indent is None else "\n" + " " * (depth * indent)

    def write(item, depth):
        if isinstance(item, Decimal):
            return _token(item)
        if type(item) in (str, int, bool, type(None)) or (type(item) is float and not exact):
            return json.dumps(item, ensure_ascii=ensure_ascii, allow_nan=False)
        if isinstance(item, dict):
            if not all(isinstance(k, str) for k in item):
                raise ValueError("JSON object keys must be strings")
            opening, closing = "{", "}"
            keys = sorted(item) if sort_keys else item
            pieces = (write(k, depth + 1) + colon + write(item[k], depth + 1) for k in keys)
        elif isinstance(item, list):
            opening, closing = "[", "]"
            pieces = (write(x, depth + 1) for x in item)
        else:
            raise ValueError("Use JSON types and Decimal from the original text for exact values")
        if not item:
            return opening + closing
        pad = line(depth + 1)
        return opening + pad + (comma + pad).join(pieces) + line(depth) + closing

    return write(value, 0)


def sha256_json(value, *, exact=False):
    """Compare channel values. A v1 message or an M seal still uses its own original digest."""
    if not exact:
        try:
            return legacy_digest(value)
        except TypeError:
            pass
    text = dumps(value, sort_keys=True, compact=True, exact=exact)
    return sha256_bytes(text.encode("utf-8"))
