"""Compare every string literal (and f-string) of two versions of a module: a readability pass must keep each
user-facing text identical, however the lines are wrapped.

Run: .venv/Scripts/python tools/probes/string_check.py BACKUP.py or2ras/steps/x.py
Prints "strings identical: True" or the strings removed / added.
"""
import ast
import sys
from collections import Counter


def strings(path: str) -> Counter:
    out = []
    for n in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        if isinstance(n, ast.JoinedStr):
            out.append(ast.unparse(n))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
    return Counter(out)


if __name__ == "__main__":
    a, b = strings(sys.argv[1]), strings(sys.argv[2])
    print("strings identical:", a == b)
    if a != b:
        print("removed:", dict(a - b))
        print("added:", dict(b - a))
