"""Standalone CLI. It can be renamed to 'coder' without changing launcher behavior."""

import sys
from multiprocessing import freeze_support

from coder.cli import main

if __name__ == "__main__":
    freeze_support()
    sys._coder_cli_only = True
    raise SystemExit(main())
