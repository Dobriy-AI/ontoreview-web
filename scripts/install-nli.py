"""Install the exact offline MiniLM assets during image build and parity CI."""

import shutil
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from ontoreview_web.nli import FILES, MODEL, REVISION, checked

folder = Path(sys.argv[1])
for name in FILES:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        try:
            url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
            with urlopen(url, timeout=180) as response, path.open("wb") as stream:
                shutil.copyfileobj(response, stream)
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))
checked(folder)
