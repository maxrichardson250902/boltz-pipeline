#!/usr/bin/env python3
"""
Manual trigger — run this to submit a FASTA job directly without the watcher.

Usage:
    python3 submit.py myprotein.fasta
    python3 submit.py /path/to/myprotein.fasta
"""

import sys
from pathlib import Path

# Import pipeline from watcher
sys.path.insert(0, str(Path(__file__).parent))
from watcher import run_pipeline

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 submit.py <path-to-fasta>")
        sys.exit(1)

    fasta = Path(sys.argv[1])
    if not fasta.exists():
        print(f"File not found: {fasta}")
        sys.exit(1)

    run_pipeline(fasta)
