"""Verify the exact measured coverage inventory before exporting Sonar exclusions."""
import argparse
import configparser
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath


def coverage_exclusions(tracked, measured, xml_paths):
    for path in tracked:
        p = PurePosixPath(path)
        if (not path or p.is_absolute() or ".." in p.parts or p.as_posix() != path
                or re.search(r'[,\s*?"\\]', path)):
            raise ValueError("ambiguous Sonar path")
    if (not measured or len(set(measured)) != len(measured)
            or len(set(xml_paths)) != len(xml_paths)
            or not set(measured) <= set(tracked) or set(measured) != set(xml_paths)):
        raise ValueError("coverage inventory mismatch")
    return ",".join(sorted(set(tracked) - set(measured)))


def export_cobertura(root, evidence, scope):
    # Keep source discovery enabled so unexecuted modules are included.
    # One repo-root source plus explicit measured files retains full filenames.
    config = configparser.ConfigParser(interpolation=None)
    with (evidence / "coverage.ini").open() as stream:
        config.read_file(stream)
    config.set("run", "source", ".")
    rc = evidence / "coverage-xml.ini"
    with rc.open("w") as stream:
        config.write(stream)
    subprocess.run([sys.executable, "-m", "coverage", "xml", "--rcfile", str(rc),
                    "-o", str(evidence / "python.xml"), *scope], cwd=root, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--evidence", type=Path, required=True)
    p.add_argument("--expected-sha", required=True)
    p.add_argument("--export", action="store_true")
    a = p.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    report = json.loads((a.evidence / "report.json").read_text())
    if sha != a.expected_sha or report["source_sha"] != sha:
        raise ValueError("coverage revision mismatch")
    tracked = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")[:-1]
    if a.export:
        coverage_exclusions(tracked, report["scope"], report["scope"])
        export_cobertura(Path.cwd(), a.evidence, report["scope"])
    tree = ET.parse(a.evidence / "python.xml")
    xml_paths = [row.attrib["filename"] for row in tree.findall(".//class")]
    exclusions = coverage_exclusions(tracked, report["scope"], xml_paths)
    if not a.export:
        print(exclusions)


if __name__ == "__main__":
    main()
