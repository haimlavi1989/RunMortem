"""Stands in for `guidellm run` in unit tests: writes a recorded report and exits.

FAKE_GUIDELLM_EXIT sets the exit code; FAKE_GUIDELLM_REPORT points at another report.
"""

import os
import shutil
import sys
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "guidellm-0.9.0-report.json"


def main(argv: list[str]) -> int:
    code = int(os.environ.get("FAKE_GUIDELLM_EXIT", "0"))
    print("fake guidellm", " ".join(argv))
    if code != 0:
        print("error: connection refused", file=sys.stderr)
        return code
    output = argv[argv.index("--output") + 1]
    path = dict(part.split("=", 1) for part in output.split(","))["path"]
    shutil.copyfile(os.environ.get("FAKE_GUIDELLM_REPORT", str(FIXTURE)), path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
