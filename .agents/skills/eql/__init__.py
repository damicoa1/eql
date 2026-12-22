"""Run the exact same CLI from the installed wheel and from a portable skill."""

import os
import sys
from pathlib import Path


def main():
    script = Path(__file__).resolve().parent / "scripts" / "eql.py"
    os.execv(sys.executable, [sys.executable, str(script), *sys.argv[1:]])
