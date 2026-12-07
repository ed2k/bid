#!/usr/bin/env python3
"""Team mode: play one board open and closed against remote Brill.

    python3 research/play_team_vs_remote_brill.py --seed 90210
    python3 research/play_team_vs_remote_brill.py --seed 90210 --samples 24

Our pair holds NS in the **open room** and EW in the **closed room**; remote
Brill fills the other two seats at each table and plays dummy for its side.
Positive net IMP means our team won the board.

This is now a wrapper around `play_vs_remote_brill.py --team`.  The table
driver — declarer/dummy routing, `.tdsl` provenance, hybrid play, the DD
verdict on the lead — lives there so both modes share one implementation;
this file exists because the name is what you look for.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "research"))

import play_vs_remote_brill as solo                                # noqa: E402


def main():
    if "--team" not in sys.argv:
        sys.argv.insert(1, "--team")
    return solo.main()


if __name__ == "__main__":
    sys.exit(main())
