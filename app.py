"""Double-click / simple entry point: GUI with no args, CLI with args."""
import sys

from ai_photo_organizer.cli import main as cli_main
from ai_photo_organizer.gui import main as gui_main

if __name__ == "__main__":
    raise SystemExit(gui_main() if len(sys.argv) == 1 else cli_main())
