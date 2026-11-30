"""Link persons extracted from free text to the spreadsheet persons. See transformer/person_reconciliation.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from transformer.person_reconciliation import main

if __name__ == "__main__":
    raise SystemExit(main())
