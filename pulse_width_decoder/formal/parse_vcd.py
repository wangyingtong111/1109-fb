import re
import sys

txt = open(sys.argv[1]).read().splitlines()
names = {}
for line in txt:
    m = re.match(r"\$var \w+ \d+ (\S+) (\S+)", line)
    if m:
        names[m.group(1)] = m.group(2)

steps = {}
cur = None
for line in txt:
    if line.startswith("#"):
        cur = int(line[1:])
        steps.setdefault(cur, {})
    elif cur is not None and line and not line.startswith(("$", "1!")):
        if line[0] == "b":
            val, sym = line[1:].split()
            steps[cur][sym] = val
        else:
            steps[cur][line[1:]] = line[0]

target = int(sys.argv[2]) if len(sys.argv) > 2 else -1
for t in sorted(steps):
    d = steps[t]
    if target < 0 or t == target:
        print(t, {names.get(s, s): v for s, v in sorted(d.items())})
