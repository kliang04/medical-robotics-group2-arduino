# Drawing robot experiments

The [run inventory](summary/run_inventory.csv) indexes 93 distinct controller runs. The controller completed 64 runs and stopped 29. One duplicate export was removed. The dataset includes returns to the origin, point moves and several hardware configurations, so the overall completion count should not be used as a drawing accuracy score.

Open the [Excel summary](experiment_summary.xlsx) for an overview. For a single trial, look up its run ID in the inventory, then open the matching CSV in [raw](raw/). All paths below are relative to this directory.

## Two V4 tracking examples

Both examples used configuration C18 and a 50 mm arm. The figures cover the drawing phase, excluding the approach to the start point.

| Run | Command | Valid paired samples | Planar RMS error |
| --- | --- | ---: | ---: |
| [R070](raw/R070.csv) | 40 mm square | 2,171 | 0.3244 mm |
| [R071](raw/R071.csv) | Custom polyline | 599 | 0.4418 mm |

The controller reconstructs position from the encoders. For each valid sample, square the differences between reconstructed and planned X and Y, then sum the two squares. The planar RMS is the square root of the mean of these sums. The logs cannot establish pen contact or the actual path on paper. [Ruler observations](summary/ruler_observations.csv) came from a separate test and cannot be paired with these trials. The earlier square runs R054 and R058 used a 55 mm arm and should be analysed separately.

## Files and measurement types

| Location | Contents |
| --- | --- |
| [Raw logs](raw/) | One de-identified CSV per run. Each retains the original order of plan, sample and event rows. |
| [Inventory](summary/run_inventory.csv) | Command, configuration alias, terminal outcome, stop reason, sample counts, gaps and quality flags for each run. |
| [Phase metrics](summary/phase_metrics.csv) | Tracking errors by phase. A run can contribute several rows. |
| [Selected samples](summary/featured_samples.csv) | Samples for the reference checks, joined to the raw logs by run ID and sample number. |
| [Counts](summary/grouped_counts.csv) | Completion and stop counts by session, configuration, task type and command. |
| [Checks](summary/checks.csv) | Four planar RMS values, three endpoint errors and four outcome counts. |
| [PID analysis](pid/) | Recorded controller windows and separate offline gain simulations. Gain variations were simulated. |
| [Inverse kinematics](ik/) | Offline analytical and damped least-squares comparisons. Timings depend on the machine. |
| [SHA256SUMS.txt](SHA256SUMS.txt) | SHA-256 digests of the published files, excluding the checksum list itself. |

## Reading a log

- `R001`–`R093` identify runs. `S1`–`S5` group them by the original UTC day in chronological order, with 33, 7, 19, 12 and 22 runs respectively. S4 and S5 together contain 8 completed and 3 stopped squares, plus 9 completed and 2 stopped polylines. Return moves are counted separately.
- `C01`–`C20` distinguish controller configurations. An alias alone cannot establish a mechanical revision. The inventory lists the available evidence.
- `host_elapsed_s` and `board_ms` measure elapsed time from the first available reading of each clock in that file. The two origins can differ. Blank values mean no value was recorded. Sample counters are retained so that excerpts can be traced to their source rows.
- `PLAN` describes requested segments. `SAMPLE` records the controller mode, targets, encoder readings and PWM commands. `EVENT` includes terminal signals. A repeated terminal event still belongs to the same run. Check the inventory for gaps or runs with no observed `RUN` samples.
- Nine runs have multiple terminal rows. Four have no observed `RUN` samples. R052 and R066 have gaps of two and three sample indices respectively. These categories overlap. No samples were interpolated.
- The data omit absolute timestamps, original filenames, device and job identifiers, and private configuration codes. The alias lookup table is excluded.

## Reproduce the checks

Run the following from this directory with Python 3.11 or newer and assertions enabled.

```sh
python verify_runs.py
```

See the [PID instructions](pid/README.md) and [IK instructions](ik/README.md) for their dependencies and separate offline checks. No robot connection is needed.
