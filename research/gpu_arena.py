#!/usr/bin/env python3
"""Backward-compatible shim re-exporting `bid.tensor_arena`."""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(REPO, "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from bid.tensor_arena import *  # noqa: F401,F403
from bid.tensor_arena import (  # noqa: F401
    _OP_MAP,
    _LEX_SORTED_CALLS,
    _build_call_hcp_windows,
    _build_score_lut,
    main,
)

if __name__ == "__main__":
    sys.exit(main())
