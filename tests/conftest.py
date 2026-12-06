import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
collect_ignore = ["e2e"]
