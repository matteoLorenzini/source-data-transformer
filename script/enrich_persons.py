"""Fill missing person data from the GND and Wikidata. See transformer/person_enrich.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from transformer.person_enrich import main

if __name__ == "__main__":
    raise SystemExit(main())
