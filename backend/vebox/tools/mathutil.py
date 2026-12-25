"""Safe arithmetic — AST-whitelisted evaluator, no ``eval`` of arbitrary code."""

from __future__ import annotations

import ast
import operator

from .registry import ToolError, tool

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 10:
            raise ToolError("That exponent is too large.")
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval(node.operand))
    raise ToolError("Only basic arithmetic is supported: + - * / // % ** and parentheses.")


@tool(
    name="math",
    description="Evaluate arithmetic expressions, e.g. '(18 * 7) + 42'.",
    parameters={
        "type": "object",
        "properties": {
            "expression": {"type": "string", "description": "Arithmetic expression"}
        },
        "required": ["expression"],
    },
)
async def calculate(expression: str) -> str:
    expr = (expression or "").strip()
    if not expr:
        raise ToolError("The expression was empty.")
    if len(expr) > 200:
        raise ToolError("That expression is too long.")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        raise ToolError("That doesn't look like a valid expression.") from None
    try:
        value = _eval(tree)
    except ToolError:
        raise
    except ZeroDivisionError:
        raise ToolError("Division by zero.") from None
    except Exception as exc:  # noqa: BLE001
        raise ToolError("I couldn't calculate that.") from exc
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{expr} = {value}"
