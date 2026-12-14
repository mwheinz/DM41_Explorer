"""
DM41_Explorer's entry point: `python -m gui.app` from src/, and the script
PyInstaller builds from (dm41explorer.spec).

The app itself is gui/dm41/app.py, built on the shared main window in
gui/common/main_window.py (GitHub issue #91). This module only runs it, so
the run command and the build stay as they were.
"""

from gui.dm41.app import main

if __name__ == "__main__":
    main()
