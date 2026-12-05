"""Source-checkout bridge; installed users never need this adapter."""
from pathlib import Path
import sys

def ensure_package():
    source = str(Path(__file__).resolve().parents[2] / 'src')
    if source not in sys.path:
        sys.path.insert(0, source)
