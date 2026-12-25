"""google_java_format.py FILE... : formats Java files in place. Run by pre-commit.

Uses the native builds of google-java-format, so no Java is needed. The first run downloads the
one for this machine into the environment that pre-commit made for this hook.
"""

import hashlib
import os
import platform
import subprocess
import sys
import urllib.request
from pathlib import Path

VERSION = "2.0.0"
BUILDS = {  # (system, machine): file, SHA-256
    ("Darwin", "arm64"): (
        "google-java-format_darwin-arm64",
        "04b13ad486bcc29ef64f7168c2d3eb330e73ae458610ba5bcf44f6018b655dc4",
    ),
    ("Linux", "aarch64"): (
        "google-java-format_linux-arm64",
        "3193ae2e3a32634a45effc9f575005e7adf202699ab4d9d6488ff1a715588d10",
    ),
    ("Linux", "x86_64"): (
        "google-java-format_linux-x86-64",
        "c351f587e6dd1f11836be7296894ea2ab3bd91847dbd14101f4f04d390380fe9",
    ),
    ("Windows", "AMD64"): (
        "google-java-format_windows-x86-64.exe",
        "6e757021d3b5a8133ca3b5b1915c4cf38dc46ad0886bc9059fcc2ccb7b6036e5",
    ),
}


def formatter():
    here = (platform.system(), platform.machine())
    if here not in BUILDS:
        sys.exit(f"google-java-format has no build for {' '.join(here)}.")
    name, sha256 = BUILDS[here]
    path = Path(sys.prefix, f"{VERSION}-{name}")
    if not path.exists():
        url = f"https://github.com/google/google-java-format/releases/download/v{VERSION}/{name}"
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != sha256:
            sys.exit(f"{url} does not have the expected SHA-256.")
        part = path.with_name(f"{path.name}.{os.getpid()}")
        part.write_bytes(data)
        part.chmod(0o755)
        part.replace(path)
    return path


sys.exit(subprocess.run([formatter(), "--replace", *sys.argv[1:]], check=False).returncode)
