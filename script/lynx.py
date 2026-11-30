"""lynx: one command for the whole data workflow. See transformer/lynx_cli.py, or: python lynx.py --help"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from transformer.lynx_cli import entry

if __name__ == "__main__":
    raise SystemExit(entry())
