"""Checks on the source files themselves."""

from pathlib import Path

ROOTS = ("apps", "config", "infrastructure", "tests", "templates")
BOM = chr(0xFEFF)


def test_no_invisible_byte_order_marks_in_source_files():
    """An invisible U+FEFF looks like an empty string in an editor, so a reviewer cannot see
    what the code does. Write it as the escape \ufeff instead (found in 3.10)."""
    base = Path(__file__).resolve().parents[2]
    offenders = [
        str(path.relative_to(base))
        for root in ROOTS
        for path in (base / root).rglob("*")
        if path.suffix in {".py", ".html"} and BOM in path.read_text(encoding="utf-8")
    ]

    assert offenders == []
