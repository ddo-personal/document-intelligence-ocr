"""Shared test setup. pytest loads this file automatically before running tests.

The code lives in scripts/ (not an installed package), so add that folder to
Python's import path; tests can then `import ocr_receipts` and so on.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
