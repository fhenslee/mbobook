from importlib.metadata import version

import mbobook


def test_version_matches_the_installed_package() -> None:
    assert mbobook.__version__ == version("mbobook")
