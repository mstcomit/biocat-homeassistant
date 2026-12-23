"""Release metadata checks."""

import json
import os
from pathlib import Path


def test_release_versions_match():
    """Keep the integration version, version file, and release tag aligned."""
    root = Path(__file__).parent.parent
    version = (root / "VERSION").read_text().strip()
    manifest = json.loads((root / "custom_components/watercryst/manifest.json").read_text())
    assert manifest["version"] == version
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        assert os.environ["GITHUB_REF_NAME"].removeprefix("v") == version
