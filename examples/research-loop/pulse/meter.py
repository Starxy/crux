'''Two teaching simulators. The caller supplies one to four input levels, for example 0 0 12 0.'''
import json
import sys
x = list(map(int, sys.argv[1:]))
if not 1 <= len(x) <= 4 or not set(x) <= {0, 12}:
    raise SystemExit("expected 1..4 inputs, 0 or 12")
prev = y = 0
rows = []
for u in x:
    y = (u + y) / 2
    rows.append({"input": u, "window": (u + prev) / 2, "lag": y})
    prev = u
print(json.dumps({"simulator": "toy-1", "rows": rows}))
