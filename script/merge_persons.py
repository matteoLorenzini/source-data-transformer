"""Merge the person lists of all sources into one persons XML. See transformer/person_merge.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from transformer.person_merge import main

if __name__ == "__main__":
    raise SystemExit(main())
