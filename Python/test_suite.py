"""Discover the demo's bundled simulator and GUI tests from the Python directory."""
from pathlib import Path


def load_tests(loader, tests, pattern):
    suite_dir = Path(__file__).resolve().parents[1] / "Tests"
    return loader.discover(str(suite_dir), pattern=pattern or "test_*.py", top_level_dir=str(suite_dir))
