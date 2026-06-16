from pathlib import Path
import sys


DESKTOP_APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DESKTOP_APP_DIR))
