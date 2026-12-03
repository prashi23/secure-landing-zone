import sys
from pathlib import Path

# generate.py lives in console/, not in a package; cost_bot comes from the cost-bot uv project.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
