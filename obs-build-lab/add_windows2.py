"""Add the windows field by editing lines, with indentation read from the file.

The previous attempt matched literal strings copied from formatted console
output, where two spaces of padding had been added by the printer. The search
text was therefore indented two spaces deeper than the file and silently matched
nothing. This version finds the anchor lines by regex and derives the indent from
whatever it actually finds.
"""

import io
import os
import re

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "server.py")

lines = io.open(P, encoding="utf-8").read().split("\n")


def indent_of(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


# ---------------------------------------------------------------- curated
curated_done = False
for i, line in enumerate(lines):
    if re.match(r'^\s*"source": "curated",\s*$', line):
        ind = indent_of(line)
        lines.insert(i + 1,
                     ind + '"windows": [[round(start, 2), round(end, 2)]],')
        curated_done = True
        break

# ---------------------------------------------------------------- scanned
scanned_done = False
for i, line in enumerate(lines):
    if re.match(r'^\s*"source": label,\s*$', line):
        ind = indent_of(line)
        lines.insert(i + 1, ind + '"windows": windows,')
        break

# now insert the computation before the matching out.append(
for i, line in enumerate(lines):
    if re.match(r'^\s*out\.append\(\{\s*$', line) and '"windows": windows,' in "\n".join(lines[i:i + 16]):
        ind = indent_of(line)
        block = [
            "",
            ind + "# The moment itself, not the padded segment: the player seeks",
            ind + "# here so a clip opens on the action rather than on whatever",
            ind + "# was on screen when the recording started.",
            ind + "#",
            ind + "# The indexes only persist the first and last hit of a segment,",
            ind + "# not each one, so a dense stretch (Deadlock with 30 hits) is",
            ind + "# covered by one continuous span rather than invented interior",
            ind + "# timestamps.",
            ind + "if label == \"laughter\":",
            ind + "    moment_a = seg.get(\"laugh_at\")",
            ind + "    moment_b = max(float(seg.get(\"laugh_at\") or 0),",
            ind + "                     float(seg.get(\"laugh_until\") or 0)) or None",
            ind + "else:",
            ind + "    moment_a = seg.get(\"first_at\")",
            ind + "    moment_b = seg.get(\"last_at\")",
            "",
            ind + "spans = []",
            ind + "if moment_a is not None:",
            ind + "    spans.append((moment_a, moment_b if moment_b is not None",
            ind + "                           else moment_a))",
            ind + "windows = _play_windows(spans, res.get(\"duration\"))",
            "",
        ]
        lines[i:i] = block
        scanned_done = True
        break

if not (curated_done and scanned_done):
    raise SystemExit(f"anchors not found: curated={curated_done} scanned={scanned_done}")

io.open(P, "w", encoding="utf-8", newline="\n").write("\n".join(lines))
print("patched by line")
print("  curated windows:", curated_done)
print("  scanned windows:", scanned_done)
