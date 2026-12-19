import sys

from .cli import main as cli_main
from .gui import main as gui_main

if __name__ == "__main__":
    # No arguments -> GUI (double-click friendly). With arguments -> CLI.
    raise SystemExit(gui_main() if len(sys.argv) == 1 else cli_main())
