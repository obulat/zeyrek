"""zeyrek and zeyrek-rs are released together, at the same version, and zeyrek
requires exactly that version of zeyrek-rs, the one the parity tests ran against."""

import re
from importlib.metadata import requires, version
from pathlib import Path

ZEYREK_RS = Path(__file__).parent.parent / "rust" / "zeyrek-rs" / "pyproject.toml"


def test_zeyrek_asks_for_zeyrek_rs_of_its_own_version():
    zeyrek_rs = re.search(
        r'^version = "(.+)"$', ZEYREK_RS.read_text("utf8"), re.MULTILINE
    )
    assert zeyrek_rs[1] == version("zeyrek")
    pins = [
        r.split(";")[0].strip() for r in requires("zeyrek") if r.startswith("zeyrek-rs")
    ]
    assert pins == [f"zeyrek-rs=={version('zeyrek')}"]
