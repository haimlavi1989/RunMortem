import runmortem


def test_version_is_exposed() -> None:
    assert runmortem.__version__ == "0.1.0"
