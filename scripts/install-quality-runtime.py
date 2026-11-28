"""Install pinned ROBOT and NLTK data at build time, never during an assessment."""

import hashlib
import os
import shutil
import sys
from pathlib import Path
from urllib.request import urlopen


def download(url, target, expected):
    target.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(url, timeout=120) as response, target.open("wb") as output:
        shutil.copyfileobj(response, output)
    if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
        target.unlink()
        raise RuntimeError(f"Checksum mismatch: {target.name}")


os.umask(0o022)
destination = Path(sys.argv[1]).resolve()
download(
    "https://github.com/ontodev/robot/releases/download/v1.9.11/robot.jar",
    destination / "robot.jar",
    "53cd275c8e4c0dad1fc2c1c34174876795cd7d6b6926e1444adcbb0cb3c7ab26",
)
download(
    "https://raw.githubusercontent.com/nltk/nltk_data/"
    "98e14261eaec2244af1db4ec5b282112444495aa/packages/corpora/stopwords.zip",
    destination / "nltk_data/corpora/stopwords.zip",
    "48c0e52d8b52546e827f53761fb30300c0ab94f70660d28bd65ba0a86270946b",
)
launcher = destination / "robot"
launcher.write_text(
    "#!/bin/sh\nexec java -Xms32m -Xmx384m -XX:+UseSerialGC "
    '-XX:+ExitOnOutOfMemoryError -jar "$(dirname "$0")/robot.jar" "$@"\n'
)
launcher.chmod(0o755)
