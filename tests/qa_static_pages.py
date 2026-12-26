#!/usr/bin/env python3
"""Compatibility entry point for the old static QA command.

The GitHub Pages edition is no longer read-only, so the old snapshot-only checks were
replaced by the full on-the-go browser QA in tests/qa_onthego_full.py (same dist-only
static server at /piplens/). Running this file runs that suite.

    python tests/qa_static_pages.py      # same as: python tests/qa_onthego_full.py
    Log: qa_onthego_full.log
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_onthego_full import main  # noqa: E402

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(1)
