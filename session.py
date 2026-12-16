"""Run a login session from a source checkout, without installing the CLI."""
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
    from panorama_se.cli import main

    raise SystemExit(main(["serve"]))
