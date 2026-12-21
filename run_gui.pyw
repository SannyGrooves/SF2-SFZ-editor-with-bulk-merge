"""Double-click launcher for the SF Forge editor (Windows: opens without a console)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sfforge.gui.app import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
