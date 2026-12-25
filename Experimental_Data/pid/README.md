# PID measurements and simulations

## Measured windows

`measured_sources.csv` links seven windows to six logged runs. In `measured_samples.csv`,
use `run_id` to open `../raw/Rxxx.csv` and match `sample_n` on RUN samples.
Both files use the first recorded board time in the full run as their origin. A window can start later.
The window offset in the sources table is relative to the first RUN row.
The five R071 polyline hold samples also appear in the full polyline window, giving 2,925 rows and 2,920 distinct samples.

`measured_summary.csv` uses feedback minus target in degrees. Hold time starts
at the first window sample. A result requires the axis to stay within its
comparison band (A ±2.10°, B ±0.60°) for the rest of the window and at least
0.5 s. Blank means inapplicable or insufficient evidence. The PWM table counts
sampled magnitudes for C18 and C19. The logs do not establish firmware or gains.

## Offline models

The `offline_*` tables compare half, nominal and double proportional gain in six
simulated step responses, plus 54 sensitivity cases per axis and gain. Plant
parameters are assumptions. `ideal_pole_crossings.csv` describes a linear model.
These results cannot establish hardware stability or an optimal gain.

## Reproduce

Run from this folder with Python 3.11 or newer. The checks use the standard
library. Rebuilding all nine tables requires NumPy and the sibling `raw` folder.
Use a new output directory. Last digits of computed poles can vary by platform.

```sh
python -B verify.py
python -B recompute.py --output rebuilt
python -B verify.py rebuilt
```
