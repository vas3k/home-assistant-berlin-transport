"""Print the Home Assistant releases to run the tests on, as a JSON list.

These are the newest patch release of each minor release of the last year: from
the one a year before the release pinned in requirements-homeassistant.txt,
which Dependabot keeps up to date, up to the pinned one, but none older than
requirements-test.txt allows for pytest-homeassistant. Each pytest-homeassistant
release is built for the Home Assistant release of the same version, so the
releases are looked up on PyPI as pytest-homeassistant releases. Used by
.github/workflows/tests.yml.
"""

import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PYPI_URL = "https://pypi.org/pypi/pytest-homeassistant/json"

type Version = tuple[int, int, int]


def parse(version: str) -> Version | None:
    """Return the parts of a release like 2026.11.3, or None for a beta."""
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if match is None:
        return None
    year, month, patch = (int(part) for part in match.groups())
    return year, month, patch


def name(version: Version) -> str:
    """Return the name of a release, like 2026.11.3."""
    return ".".join(str(part) for part in version)


def required(file_name: str, prefix: str) -> Version:
    """Return the version after `prefix` in a requirements file.

    A missing patch version, as in `pytest-homeassistant>=2026.12`, counts as 0.
    """
    text = (ROOT / file_name).read_text(encoding="utf-8")
    match = re.search(
        rf"^{re.escape(prefix)}(\d+)\.(\d+)(?:\.(\d+))?\s*$", text, re.MULTILINE
    )
    if match is None:
        sys.exit(f"No {prefix}<version> in {file_name}")
    year, month, patch = match.groups(default="0")
    return int(year), int(month), int(patch)


def released_versions() -> list[Version]:
    """Return the releases of pytest-homeassistant on PyPI that are not yanked."""
    with urllib.request.urlopen(PYPI_URL, timeout=30) as response:
        releases: dict[str, list[dict[str, Any]]] = json.load(response)["releases"]
    return [
        version
        for release, files in releases.items()
        if (version := parse(release)) is not None
        and any(not file["yanked"] for file in files)
    ]


def main() -> None:
    """Print the newest patch release of each minor release of the last year.

    That is from the minor release a year before the pinned one up to the
    pinned one, but none older than requirements-test.txt allows.
    """
    pinned = required("requirements-homeassistant.txt", "homeassistant==")
    pinned_year, pinned_minor, _ = pinned
    oldest = max(
        required("requirements-test.txt", "pytest-homeassistant>="),
        (pinned_year - 1, pinned_minor, 0),
    )
    newest: dict[tuple[int, int], Version] = {}
    for version in released_versions():
        if oldest <= version <= pinned:
            minor = version[:2]
            newest[minor] = max(newest.get(minor, version), version)
    if pinned not in newest.values():
        sys.exit(
            f"There is no pytest-homeassistant {name(pinned)} on PyPI to test the "
            "Home Assistant release pinned in requirements-homeassistant.txt"
        )
    print(json.dumps([name(version) for version in sorted(newest.values())]))


if __name__ == "__main__":
    main()
