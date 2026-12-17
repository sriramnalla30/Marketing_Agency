"""Builds the standalone public demo: one HTML file made from the invented fixture and the app's own assets.

python code/scripts/build_demo.py --out dist/index.html

Only the files named in ALLOWLIST are read. No folder is walked: no dataset, run, trace, log or environment file can
end up in the page. No network, no model, no key. The page opens from disk with nothing installed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.demo_adapter import build_replay  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]  # the project root, the folder that holds code/
TEMPLATE = "code/scripts/ui/page.html"
STYLE = "code/scripts/ui/app.css"
# The shared renderers and the playback screen. The live screens, which talk to a server, are left out.
SCRIPTS = tuple(f"code/scripts/ui/{name}" for name in ("common.js", "artifacts.js", "agent.js", "answer.js", "replay.js"))
FIXTURE = "code/demo/demo_fixture.json"
ALLOWLIST = (TEMPLATE, STYLE, *SCRIPTS, FIXTURE)
DATA_BLOCK = '<script type="application/json" id="data">/*DATA*/</script>'
UNSAFE = (
    ("a web address", re.compile(r"https?:", re.IGNORECASE)),
    ("a path of a computer", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\+|/)[A-Za-z0-9_.]|/home/|/Users/")),
    ("something that looks like a key",
     re.compile("sk-" + r"(?:(?:air|ant|proj|svcacct|or-v1)-[A-Za-z0-9_\-]{8,}|[A-Za-z0-9]{24,})")),
)


def _read(root: Path, name: str) -> str:
    if name not in ALLOWLIST:
        raise ValueError(f"{name} is not on the list of files the demo may be made from")
    return (root / name).read_text(encoding="utf-8")


def page(root: Path | None = None) -> str:
    """The whole file. `<` is written as an escape inside the data, so that no text can end its block."""
    root = Path(root or ROOT)
    replay = build_replay(json.loads(_read(root, FIXTURE)))
    embedded = json.dumps(replay, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    template = _read(root, TEMPLATE).replace("/*STYLE*/", _read(root, STYLE), 1)
    template = template.replace("/*SCRIPT*/", "\n".join(_read(root, name) for name in SCRIPTS), 1)
    head, found, tail = template.partition(DATA_BLOCK)
    if not found:
        raise ValueError("page.html has no place for the data")
    return f'{head}<script type="application/json" id="replay">{embedded}</script>{tail}'


def _refuse(why: str) -> int:
    print(f"not written: {why}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the standalone Campaign Desk demo")
    parser.add_argument("--out", default="dist/index.html")
    args = parser.parse_args(argv)
    root, target = Path(ROOT).resolve(), Path(args.out).resolve()
    if target.suffix.lower() != ".html":
        return _refuse("--out must name an .html file")
    if target in [(root / name).resolve() for name in ALLOWLIST] or target.is_relative_to(root / "dataset"):
        return _refuse("--out points at an input of this project")
    try:
        text = page(root)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return _refuse(f"an input cannot be used ({type(error).__name__})")
    for what, pattern in UNSAFE:
        if pattern.search(text):
            return _refuse(f"the page would hold {what}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"written: {args.out} ({len(text.encode('utf-8')) / 1000:.0f} KB, precomputed example, no model, no network)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
