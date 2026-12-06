"""Windows entry point, frozen into Lightbox.exe by PyInstaller (lightbox.spec)."""

import os
import sys

# ffmpeg.exe and ffprobe.exe sit next to Lightbox.exe: put that folder on PATH
# before Lightbox looks for them (constants.py).
here = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
os.environ["PATH"] = here + os.pathsep + os.environ.get("PATH", "")

from lightbox.app import main  # noqa: E402

sys.exit(main())
