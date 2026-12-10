"""Compare two folders of .musicxml outputs, ignoring the encoding date and the (random) part ids."""
import pathlib, re, sys

def norm(text):
    text = re.sub(r'<encoding-date>.*?</encoding-date>', '', text)
    ids = {}
    return re.sub(r'id="(P[0-9a-f]+)"', lambda m: 'id="P%d"' % ids.setdefault(m.group(1), len(ids)), text)

a, b = map(pathlib.Path, sys.argv[1:3])
for f in sorted(a.glob('*.musicxml')):
    g = b / f.name
    if not g.exists():
        print('MISSING', f.name); continue
    x, y = norm(f.read_text()), norm(g.read_text())
    if x == y:
        print('same    ', f.name, len(x))
    else:
        xl, yl = x.splitlines(), y.splitlines()
        n = sum(1 for p, q in zip(xl, yl) if p != q) + abs(len(xl) - len(yl))
        i = next((i for i, (p, q) in enumerate(zip(xl, yl)) if p != q), min(len(xl), len(yl)))
        print('DIFFERS ', f.name, f'{n} lines, first at line {i + 1}:', xl[i:i + 1], yl[i:i + 1])
