"""Unit-aware calculator tool for arm B2/B3 (the PAL-style baseline).

The model writes one arithmetic expression; quantities are written Q(value, 'unit'). It is a fair
baseline: units are converted correctly (Pint + oilfield aliases), but the tool does NOT know
which equation applies or whether a variable is missing. That judgement stays with the model.

Evaluation walks the AST and allows only numbers, strings inside Q()/to(), arithmetic operators and
a fixed set of math functions. No eval, no attribute access, no names beyond the allow-list.
"""

from __future__ import annotations

import ast
import math
import operator

from petropi.physics.units import Q_, normalize_unit

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow}
_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos}


def _mag(x):
    if hasattr(x, "to"):
        dimless = x.to("dimensionless")
        return dimless.magnitude
    return x


_FUNCS = {
    "ln": lambda x: math.log(_mag(x)),
    "log": lambda x: math.log(_mag(x)),
    "log10": lambda x: math.log10(_mag(x)),
    "exp": lambda x: math.exp(_mag(x)),
    "sqrt": lambda x: x ** 0.5,
    "Q": lambda v, u: Q_(float(v), normalize_unit(u)),
    "to": lambda q, u: q.to(normalize_unit(u)),
}
_CONSTS = {"pi": math.pi, "e": math.e}
MAX_LEN = 400


class CalcError(ValueError):
    pass


def _ev(node):
    if isinstance(node, ast.Expression):
        return _ev(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _ev(node.left), _ev(node.right)
        if isinstance(node.op, ast.Pow) and abs(_mag(right)) > 10:
            raise CalcError("exponent too large")
        return _BIN[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_ev(node.operand))
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS \
            and not node.keywords:
        return _FUNCS[node.func.id](*[_ev(a) for a in node.args])
    raise CalcError(f"not allowed: {ast.dump(node)[:60]}")


def evaluate(expression: str) -> str:
    """Return the result as text, or an error message the model can read."""
    if len(expression) > MAX_LEN:
        return "error: expression too long"
    try:
        val = _ev(ast.parse(expression, mode="eval"))
    except (CalcError, SyntaxError, ZeroDivisionError, ValueError, TypeError, OverflowError) as e:
        return f"error: {e}"
    except Exception as e:  # pint dimensionality errors and similar
        return f"error: {type(e).__name__}: {e}"
    if hasattr(val, "units"):
        return f"{val.magnitude:.6g} {val.units:~}"
    if isinstance(val, (int, float)):
        return f"{val:.6g}"
    return "error: result is not a number"


TOOL_SPEC = {
    "name": "calculate",
    "description": (
        "Evaluate one arithmetic expression exactly. Use Q(value, 'unit') for quantities with units "
        "(oilfield units such as md, cp, ft, STB, RB, psi, bbl/day are understood) and to(q, 'unit') "
        "to convert. Functions: ln, log10, exp, sqrt. Example: "
        "to(Q(10,'md')*Q(50,'ft')/(141.2*1.2*Q(2,'cp')*(ln(1000/0.3)+2)), 'md*ft/cp')"),
    "input_schema": {"type": "object", "properties": {"expression": {"type": "string"}},
                     "required": ["expression"]},
}
