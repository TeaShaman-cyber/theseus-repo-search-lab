import sys
from pathlib import Path


def unsafe_direct():
    return Path(sys.argv[1]).read_text()


def read_parameter(name):
    return (Path(name) / "receipt.json").read_text()


def trusted_fixed():
    return Path("producer/accepted-corpora.json").read_text()


def authorized_local_file(root):
    # This is intentionally a legitimate caller-authorized local file read.
    return (Path(root) / "data.txt").read_text()


def read_catalog_entry(source):
    # Source ID selects a constant path, not a filename.
    allowed = {"example": Path("producer/accepted-corpora.json")}
    return allowed[source].read_text()
