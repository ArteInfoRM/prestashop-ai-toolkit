# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Arte e Informatica di Loris Modena e C. s.a.s.
"""Check Git-visible files or staged contents without displaying secret values."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSIGNMENT = re.compile(
    rb'''["']?(?:api_key|client_secret|access_token|password)["']?\s*[:=]\s*["']([^"'\r\n]+)["']''',
    re.IGNORECASE,
)
PLACEHOLDERS = {b"REPLACE_LOCALLY", b"[REDACTED]"}


def git(*arguments):
    return subprocess.check_output(["git", "-C", str(ROOT), *arguments], stderr=subprocess.DEVNULL)


def inspect_content(path, content):
    """Return reasons only, never matched data."""
    reasons = []
    name = Path(path).name
    if path.startswith("local/") or name == ".env" or name.startswith(".env."):
        reasons.append("local or environment file must not be tracked")
    if name.endswith((".pem", ".key", ".local.json")):
        reasons.append("potential credential file must not be tracked")
    if any(match.group(1) not in PLACEHOLDERS for match in ASSIGNMENT.finditer(content)):
        reasons.append("potential literal secret assignment")
    if re.search(rb"Authorization\s*[:=]\s*Basic\s+[A-Za-z0-9+/=]{16,}", content, re.IGNORECASE):
        reasons.append("potential Basic authentication header")
    if re.search(rb"https?://[^\s/]+:[^\s/]+@", content):
        reasons.append("credentials embedded in URL")
    if re.search(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", content):
        reasons.append("private key material")
    return reasons


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="Inspect Git index contents")
    args = parser.parse_args(argv)
    try:
        filenames = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z") if args.staged else git(
            "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        failures = []
        for raw_path in sorted(set(filenames.split(b"\0")) - {b""}):
            path = raw_path.decode("utf-8")
            if args.staged:
                content = git("show", ":" + path)
            else:
                file = ROOT / path
                if file.is_symlink():
                    failures.append((path, ["symlink needs explicit review"]))
                    continue
                if not file.exists():
                    continue
                content = file.read_bytes()
            reasons = inspect_content(path, content)
            if reasons:
                failures.append((path, reasons))
        for path, reasons in failures:
            print("Blocked file {}: {}".format(ascii(path), "; ".join(reasons)), file=sys.stderr)
        if failures:
            return 1
        print("Secret check passed for {} files; review the diff before committing.".format(
            len(set(filenames.split(b"\0")) - {b""})))
        return 0
    except (OSError, subprocess.CalledProcessError, UnicodeError):
        print("Secret check failed: cannot inspect the Git repository.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
