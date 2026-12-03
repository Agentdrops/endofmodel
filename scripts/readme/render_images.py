"""Regenerate the terminal screenshots in docs/assets/ from real endofmodel output.

Run it when dates or the CLI output change, from the repo root:

    pip install rich                      # anywhere; only this script needs it
    python scripts/readme/render_images.py . docs/assets

It runs the repo's .venv (with endofmodel and openai installed), colours the output and
exports it with rich. Notice URLs are shortened to [...]. banner.svg and how-it-works.svg
are drawn by hand and are not touched.
"""

import io
import re
import subprocess
import sys
from pathlib import Path

from rich.console import Console
from rich.terminal_theme import TerminalTheme
from rich.text import Text

REPO, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
PY = str(REPO / ".venv/bin/python")
DEMO = str(Path(__file__).with_name("guard_demo.py"))
URL = re.compile(r" \[https?://[^\]]+\]")

THEME = TerminalTheme(
    (13, 17, 23),
    (230, 237, 243),
    [
        (13, 17, 23),
        (255, 123, 114),
        (63, 185, 80),
        (210, 153, 34),
        (88, 166, 255),
        (188, 140, 255),
        (57, 197, 207),
        (177, 186, 196),
    ],
    [
        (110, 118, 129),
        (255, 161, 152),
        (86, 211, 100),
        (227, 179, 65),
        (121, 192, 255),
        (210, 168, 255),
        (86, 212, 221),
        (240, 246, 252),
    ],
)

STYLES = [
    (r"^\$ .*", "bold #e6edf3"),
    (r"^#.*", "#8b949e"),
    (r"✖.*?(?=  )", "bold #ff7b72"),
    (r"~ ", "bold #d29922"),
    (r"· ", "#8b949e"),
    (r"\bretired( on)? \d{4}-\d\d-\d\d", "#ff7b72"),
    (r"was retired on \d{4}-\d\d-\d\d and no longer works", "#ff7b72"),
    (r"retires( on)? \d{4}-\d\d-\d\d( \(\d+d\)| \(\d+ days left\))?", "#d29922"),
    (r"is deprecated", "#d29922"),
    (r"-> (use )?[\w.\-]+", "bold #3fb950"),
    (r"\[docs\]", "#8b949e"),
    (r"^FAILED:.*", "bold #ff7b72"),
    (r"^endofmodel:", "bold #d2a8ff"),
    (r"answered with '[^']+'", "bold #ff7b72"),
    (r"\bDeprecatedModelWarning|\bModelRedirectedWarning", "bold #d29922"),
]


def run(cmd, **kw):
    p = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, **kw)
    return URL.sub(" [...]", p.stdout + p.stderr).rstrip("\n")


def colour(block: str) -> Text:
    t = Text(block)
    for pat, style in STYLES:
        t.highlight_regex(re.compile(pat, re.M), style)
    return t


def save(name, title, parts, width):
    c = Console(record=True, width=width, file=io.StringIO(), force_terminal=True)
    for i, part in enumerate(parts):
        if i:
            c.print()
        c.print(colour(part), soft_wrap=False, overflow="fold")
    c.save_svg(str(OUT / name), title=title, theme=THEME, font_aspect_ratio=0.61)
    print("wrote", OUT / name)


cli = [PY, "-m", "endofmodel"]

check_cmd = ["check", "gpt-4o-2024-05-13", "claude-opus-4-5-20251101", "gpt-6-luna"]
save(
    "demo-check.svg",
    "endofmodel check",
    [
        "$ endofmodel " + " ".join(check_cmd) + "\n" + run(cli + check_cmd),
    ],
    122,
)

fixture = REPO / "tests/fixtures/scan-project"
scan_out = subprocess.run(cli + ["scan", "."], cwd=fixture, capture_output=True, text=True)
save(
    "demo-scan.svg",
    "endofmodel scan",
    [
        "$ endofmodel scan .\n"
        + scan_out.stdout.rstrip()
        + "\n$ echo $?\n"
        + str(scan_out.returncode),
    ],
    96,
)

guard = run([PY, DEMO])
log_lines = [ln for ln in guard.splitlines() if ln.startswith("endofmodel:")]
save(
    "demo-guard.svg",
    "python app.py",
    [
        "# client = OpenAI(http_client=endofmodel.http_client())\n$ python app.py\n"
        + "\n".join(log_lines),
    ],
    122,
)
