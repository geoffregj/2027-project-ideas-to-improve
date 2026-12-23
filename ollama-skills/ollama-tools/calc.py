#!/usr/bin/env python3
"""calc.py - safe calculator.  Usage: calc.py "12*(3+4)/2" """
import ast, math, operator as op, os, sys

OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
       ast.Pow: op.pow, ast.Mod: op.mod, ast.FloorDiv: op.floordiv,
       ast.USub: op.neg, ast.UAdd: op.pos}
FUNCS = {n: getattr(math, n) for n in
         ("sqrt", "sin", "cos", "tan", "log", "log10", "exp", "floor", "ceil",
          "radians", "degrees", "factorial")}
FUNCS.update(abs=abs, round=round, min=min, max=max)
CONST = {"pi": math.pi, "e": math.e}


def ev(n):
    if isinstance(n, ast.Expression):
        return ev(n.body)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
        return n.value
    if isinstance(n, ast.BinOp) and type(n.op) in OPS:
        a, b = ev(n.left), ev(n.right)
        if isinstance(n.op, ast.Pow) and abs(b) > 1000:
            raise ValueError("exponent too big")
        return OPS[type(n.op)](a, b)
    if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
        return OPS[type(n.op)](ev(n.operand))
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) \
            and n.func.id in FUNCS and not n.keywords:
        return FUNCS[n.func.id](*[ev(a) for a in n.args])
    if isinstance(n, ast.Name) and n.id in CONST:
        return CONST[n.id]
    raise ValueError("not allowed in expression")


def main():
    if len(sys.argv) < 2:
        sys.exit('error: give an expression, e.g. calc.py "2*(3+4)"')
    expr = " ".join(sys.argv[1:]).replace("^", "**").replace(",", "")
    try:
        r = ev(ast.parse(expr, mode="eval"))
    except ZeroDivisionError:
        sys.exit("error: division by zero")
    except Exception as e:
        sys.exit(f"error: {e}")
    if isinstance(r, float) and r.is_integer() and abs(r) < 1e15:
        r = int(r)
    out = r if isinstance(r, int) else format(r, ".10g")
    try:  # keep a log so you can check the tool was really used
        from datetime import datetime
        with open(os.path.expanduser("~/ollama-tools/calc.log"), "a") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} | {expr} = {out}\n")
    except Exception:
        pass
    print(out)


if __name__ == "__main__":
    main()
