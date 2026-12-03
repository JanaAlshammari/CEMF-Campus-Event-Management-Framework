"""The frontend's cache-busting version must match everywhere, or browsers keep (or
endlessly reload) old pages after an update."""

import json
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def test_asset_version_is_the_same_everywhere():
    auth = (FRONTEND / "js" / "auth.js").read_text(encoding="utf-8")
    version = re.search(r'CEMF_ASSET_VERSION = "(\d+)"', auth).group(1)
    assert json.loads((FRONTEND / "js" / "version.json").read_text())["version"] == version
    pages = [FRONTEND / "index.html", *sorted((FRONTEND / "pages").glob("*.html"))]
    for page in pages:
        for found in re.findall(
            r'(?:src|href)="/(?:js|css)/[\w.-]+\?v=(\d+)"', page.read_text(encoding="utf-8")
        ):
            assert found == version, f"{page.name} uses ?v={found}, auth.js says {version}"


def test_every_page_is_refreshed_after_an_update():
    auth = (FRONTEND / "js" / "auth.js").read_text(encoding="utf-8")
    listed = re.search(r"CEMF_CACHED_URLS = \[(.*?)\];", auth, re.S).group(1)
    for page in (FRONTEND / "pages").glob("*.html"):
        if page.name.startswith("zz-"):
            continue
        assert f'"{page.stem}"' in listed, f"{page.name} is missing from CEMF_CACHED_URLS"


def test_frontend_scripts_are_ascii():
    for script in (FRONTEND / "js").glob("*.js"):
        assert script.read_text(encoding="utf-8").isascii(), f"{script.name} has non-ASCII text"
