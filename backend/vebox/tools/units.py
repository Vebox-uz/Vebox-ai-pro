"""Unit conversions (length, mass, temperature) — speakable results."""

from __future__ import annotations

from .registry import ToolError, tool

# Base-unit factors (metres, kilograms) for linear units.
_LENGTH = {
    "mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0,
    "in": 0.0254, "ft": 0.3048, "yd": 0.9144, "mi": 1609.344,
}
_MASS = {
    "mg": 1e-6, "g": 0.001, "kg": 1.0, "t": 1000.0,
    "oz": 0.028349523125, "lb": 0.45359237,
}
_CATEGORIES: dict[str, dict[str, float]] = {
    "length": _LENGTH,
    "mass": _MASS,
}


def _convert_linear(value: float, src: str, dst: str, table: dict[str, float]) -> float:
    if src not in table:
        raise ToolError(f"Unknown unit '{src}'. Known: {', '.join(sorted(table))}.")
    if dst not in table:
        raise ToolError(f"Unknown unit '{dst}'. Known: {', '.join(sorted(table))}.")
    return value * table[src] / table[dst]


def _convert_temperature(value: float, src: str, dst: str) -> float:
    src, dst = src.lower(), dst.lower()
    if src == dst:
        return value
    # Normalize to Celsius.
    if src == "c":
        c = value
    elif src == "f":
        c = (value - 32.0) * 5.0 / 9.0
    elif src == "k":
        c = value - 273.15
    else:
        raise ToolError("Temperature units: c, f, k.")
    if dst == "c":
        return c
    if dst == "f":
        return c * 9.0 / 5.0 + 32.0
    if dst == "k":
        return c + 273.15
    raise ToolError("Temperature units: c, f, k.")


@tool(
    name="units",
    description=(
        "Convert between units. Length (mm, cm, m, km, in, ft, yd, mi), "
        "mass (mg, g, kg, t, oz, lb), temperature (c, f, k)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "value": {"type": "number", "description": "Numeric value to convert"},
            "from_unit": {"type": "string", "description": "Source unit, e.g. 'km'"},
            "to_unit": {"type": "string", "description": "Target unit, e.g. 'mi'"},
        },
        "required": ["value", "from_unit", "to_unit"],
    },
)
async def convert(value: float, from_unit: str, to_unit: str) -> str:
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ToolError("The value must be a number.") from None
    src = (from_unit or "").strip().lower()
    dst = (to_unit or "").strip().lower()

    temp_units = {"c", "f", "k", "celsius", "fahrenheit", "kelvin"}
    if src in temp_units or dst in temp_units:
        alias = {"celsius": "c", "fahrenheit": "f", "kelvin": "k"}
        src, dst = alias.get(src, src), alias.get(dst, dst)
        result = _convert_temperature(value, src, dst)
        return f"{value:g}°{src.upper()} = {round(result, 4):g}°{dst.upper()}"

    for table in _CATEGORIES.values():
        if src in table and dst in table:
            result = _convert_linear(value, src, dst, table)
            return f"{value:g} {src} = {round(result, 6):g} {dst}"
    raise ToolError(
        "I couldn't match those units. Try length (m, km, ft, mi), mass (kg, lb), "
        "or temperature (c, f, k)."
    )
