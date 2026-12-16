import fraudguard


def test_package_exposes_version() -> None:
    assert fraudguard.__version__ == "0.1.0"
