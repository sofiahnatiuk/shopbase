"""The committed Ukrainian catalog: complete, valid, and compiled from the current .po file.

Needs GNU gettext's ``msgfmt`` (installed in the dev image); skipped without it.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.conf import settings

CATALOG = Path(settings.BASE_DIR) / "locale" / "uk" / "LC_MESSAGES"
MSGFMT = shutil.which("msgfmt")

pytestmark = pytest.mark.skipif(MSGFMT is None, reason="GNU gettext (msgfmt) is not installed")


def msgfmt(*args):
    return subprocess.run([MSGFMT, *args], capture_output=True, text=True, check=True)


def test_every_message_is_translated_and_valid():
    # --check verifies the header and that placeholders match in every translation.
    result = msgfmt("--check", "--statistics", "-o", os.devnull, str(CATALOG / "django.po"))

    assert "fuzzy" not in result.stderr
    assert "untranslated" not in result.stderr
    assert "warning" not in result.stderr


def test_the_committed_mo_file_is_up_to_date(tmp_path):
    compiled = tmp_path / "django.mo"

    msgfmt("-o", str(compiled), str(CATALOG / "django.po"))

    assert compiled.read_bytes() == (CATALOG / "django.mo").read_bytes(), (
        "Run: python manage.py compilemessages -l uk --ignore venv"
    )
