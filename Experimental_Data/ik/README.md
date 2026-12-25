# Offline inverse kinematics benchmark

`points.csv` pairs analytical and damped least-squares (DLS) solutions for
382 targets. `summary.csv` groups outcomes by target set, method and geometric
reachability. `coverage.csv` gives modelled area within a 78 × 78 mm rectangle.
All distances refer to model geometry. The benchmark does not measure pen accuracy.

Both solvers passed all 356 reachable cases. DLS also accepted
`B_subtolerance_outside`, a target 0.0000005 mm outside the boundary, within
the 0.000001 mm residual tolerance. This is recorded as a false acceptance.

`timings.csv` holds 21 timed calls per target and method after three warm-ups,
in microseconds. Join on `case` and `method`. Timings depend on the machine
and load. Rebuilding generates new timings and timing summaries.

## Verify saved tables

Run from this folder with Python 3.11 or newer. The checks use the standard library.

```sh
python -B verify_results.py
```

## Rerun both solvers

Use the project's `v4-final-centre` release asset
`Group2_Plotter_V4_Final_50mm.zip` (supplied separately). Its SHA-256 must match
`5e372c41a4e0a0ba38fbfc1a19026d0243ad40492e64ec3b8a1668b4668ac0ea`.
Replace the example ZIP path with its local path. Choose a new output directory.

```sh
python -B run_ik.py --release ../../Group2_Plotter_V4_Final_50mm.zip --output rebuilt
python -B verify_results.py rebuilt
```
