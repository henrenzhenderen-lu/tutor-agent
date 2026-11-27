"""第 3～4 天评测入口：python scripts/day3_eval.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.run_eval import main

if __name__ == "__main__":
    main()
