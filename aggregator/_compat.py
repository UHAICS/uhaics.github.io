"""Python 3.10 support (babylon runs 3.10): tomllib is 3.11+, tomli is its backport."""

try:
    import tomllib  # noqa: F401
except ModuleNotFoundError:  # Python 3.10: pip install --user tomli
    import tomli as tomllib  # noqa: F401
