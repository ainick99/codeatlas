import re

import codeatlas_analysis


def test_package_exposes_its_installed_version() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", codeatlas_analysis.__version__)
