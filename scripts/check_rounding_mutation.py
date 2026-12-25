"""Temporarily introduce a known rounding regression and require the test to fail."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
source = root / "app" / "money.py"
original = source.read_bytes()
mutated = original.replace(b"ROUND_DOWN, localcontext", b"ROUND_DOWN, ROUND_HALF_UP, localcontext")
mutated = mutated.replace(b"rounding=ROUND_DOWN", b"rounding=ROUND_HALF_UP")
if mutated == original or b"rounding=ROUND_HALF_UP" not in mutated:
    raise SystemExit("Mutation target not found; no test run.")

command = [sys.executable, "-B", "-m", "unittest", "tests.test_money.MoneyTests.test_rounding_boundary"]
try:
    source.write_bytes(mutated)
    run = subprocess.run(command, cwd=root, capture_output=True, text=True)
    print(run.stdout + run.stderr)
    if run.returncode == 0 or "0.0020" not in run.stderr or "AssertionError" not in run.stderr:
        raise SystemExit("Expected rounding-specific test failure was not observed.")
    print("Mutation caught: HALF_UP over-credits the boundary case.")
finally:
    source.write_bytes(original)

restored = subprocess.run(command, cwd=root)
if restored.returncode:
    raise SystemExit("Original implementation failed after restoration.")
print("Original ROUND_DOWN restored and passing.")
