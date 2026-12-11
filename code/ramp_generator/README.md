# EPICA Ramp Generator

Tkinter application for building 32-bit EPICA power-supply register sequences.
The editor lets you compose the target points of a ramp, inspect its preview,
save the source table as CSV, and reload a saved table later.

The editor is in `ramp.py`; `triangular_ramp.py` provides a separate generator
without GUI dependencies. Both use only the Python standard library.

## Requirements and startup

Python 3.10 or newer is required. No additional packages are needed.

From the project folder on Windows:

```powershell
py -3 ramp.py
```

Alternatively:

```bash
python ramp.py
```

Exports leave the editor open so both formats can be saved. When the editor is
closed after a successful export, the standalone program prints the last export:

1. `dt` in microseconds;
2. the register sequence as `0xXXXXXXXX, 0xXXXXXXXX, ...`;
3. the number of generated samples.

## Editor workflow

Each table row represents a target state. The first row is the initial point;
each later row defines the segment that starts at the preceding row.

| Field | Allowed values | Meaning |
| --- | --- | --- |
| `EN` | `0` or `1` | Output enable. |
| `POL` | `0` or `1` | Polarity: `0` positive, `1` negative. |
| `LOAD` | `0` or `1` | Load bit. |
| `PRE` | `0`-`255` | Standard preregulation value. |
| `PWM` | `0`-`255` | PWM duty-cycle value. |
| `4E` | `0` or `1` | Preregulation source selector. |
| `PWM4Q` | `0`-`255` | Alternative preregulation value used when `4E=1`. |
| `STEP` | Integer greater than or equal to `0` | Number of samples in the incoming segment. |
| `NOTE` | Free text | Row annotation; it is not written to the register. |

Double-click a table cell to edit it. The row controls add, remove, move, or
clear rows. The preview refreshes shortly after an edit, or immediately with
**Refresh**.

Right-click inside any analog panel or digital lane to add a target point.
The horizontal position snaps to an integer sample boundary; analog values snap
to integers from -255 to 255 and digital values to 0 or 1. The incoming `STEP`
is split between the new point and the existing destination, preserving the
total sample count and duration. Other analog values are taken from the preview
at that position and digital states from the destination of the segment.
Clicking an existing time boundary edits its row rather than adding a duplicate.
At coincident boundaries (`STEP=0`), the last row at that time is edited.
All six plots show a marker at each row's time; the selected row is highlighted.
The table remains editable and its changes redraw the markers and curves.

Analog curves share the row's `POL` bit: clicking a negative value sets `POL=1`,
clicking a positive value sets `POL=0`, and zero keeps the current polarity.
Consequently changing polarity affects all three analog channels of that row.
The existing sample-generation rules below also apply to split segments,
including segments with `STEP=1`.

`dt` is the constant period between samples, in microseconds. `decim` is a
global value from `0` to `7`, written into every generated register word.

## CSV import and export

**Export CSV** validates the current sequence, opens a save dialog, then
writes the table on the left. It also preserves the existing API result:
`ramp_generator()` returns the latest exported `(dt, sequence)` when the editor closes.
Cancelling the save dialog leaves the editor open.

**Export string** shows the unchanged `0xXXXXXXXX, 0xXXXXXXXX, ...` register
string with a **Copy string** button, and saves the same text beside `ramp.py`
as `waveform_<name>.txt`. Characters unsuitable for filenames are replaced with
underscores. Exporting the same name again replaces its TXT file.

The **Waveform name** entry is saved as a two-column metadata record before
the existing table header:

```csv
waveform_name,My waveform
```

Import restores that name. Legacy CSV files without the metadata record remain
accepted and load with an empty waveform name. The table columns, encoding,
save dialog and numerical settings are unchanged.

**Import CSV** opens a file dialog, validates all rows before changing the
editor, replaces the current table, and immediately redraws the ramp preview.

The exported CSV uses UTF-8 encoding and this table header, after the name record:

```csv
enable,pol,load,pre,pwm,pwm4e,pwm4q,step,note
```

The importer requires that header and at least two valid table rows. It also
accepts the visible uppercase column headings for compatibility with manually
prepared tables, including the legacy `NOTA` heading. Notes can contain commas
and are handled as standard quoted CSV fields.

Example:

```csv
enable,pol,load,pre,pwm,pwm4e,pwm4q,step,note
1,1,0,0,0,0,0,0,start
1,1,0,210,200,0,0,60,negative ramp
1,1,0,0,0,0,0,60,return to zero
```

The CSV stores the name and table. `dt` and `decim` remain editor-wide settings,
so set them before exporting or after importing a table.

## Ramp generation rules

For the transition from row `i` to row `i + 1`:

- `STEP` in the destination row determines the number of generated samples;
- `PRE`, `PWM`, and `PWM4Q` are linearly interpolated, including the starting
  and ending values;
- `EN`, `POL`, `LOAD`, and `4E` immediately use the destination-row value and
  stay constant throughout the segment;
- a destination row with `STEP = 0` does not generate samples.

At least one valid segment is required. The editor reports invalid values in
both the preview and export workflow.

When `4E = 0`, the preregulation bits receive `PRE`; when `4E = 1`, they
receive `PWM4Q`. Both source values are still interpolated. To avoid a
discontinuity when `4E` changes, make `PRE` and `PWM4Q` equal at the switching
point.

## 32-bit register layout

```
31          28 27 26 25 24 23                 16 15                 8 7      0
┌─────────────┬──┬──┬──┬──┬─────────────────────┬─────────────────────┬────────┐
│ pol │ decim │L │4E│0 │EN│       prereg        │         PWM         │   0    │
└─────────────┴──┴──┴──┴──┴─────────────────────┴─────────────────────┴────────┘
```

- bit 31: `pol`;
- bits 30:28: global `decim` value, fixed for the entire ramp;
- bit 27: `load`;
- bit 26: `pwm4e`, also called `4E`;
- bit 24: `enable`;
- bits 23:16: effective preregulation value;
- bits 15:8: PWM duty-cycle value;
- bits 25 and 7:0: always zero.

## Python integration

### Triangular ramp without a GUI

Use the separate, standalone `triangular_ramp.py` module:

```python
from triangular_ramp import generate_triangular_ramp

dt_us, sequence = generate_triangular_ramp(duration_ms=150, floating_potential=-20)
num_samples = len(sequence.split(", "))
actual_duration_ms = num_samples * dt_us / 1000
# dt_us = 625, num_samples = 240, actual_duration_ms = 150

# Include three holds, with PWM4Q at 50% full scale alternating on/off each sample.
dt_us, sequence = generate_triangular_ramp(
    duration_ms=150, floating_potential=-20, dead_time_ms=5,
    pwm4q_percent=50, intermittency=1,
    pre_percent=80, pwm_percent=60,
)
# 240 samples at 625 us: 135 ms of triangular legs + three 5 ms holds = 150 ms.
```

The ramp duration includes all four legs and all three dead-time holds:
`0 -> negative peak -> 0 -> positive peak -> 0`. The optional `pre_percent`
and `pwm_percent` parameters set the peak magnitude of each channel as 0..100%
of the full register range 255, subject to the automatic positive-half cap below.
Values are rounded to the nearest integer with halfway values rounded up:
80% gives a configured PRE peak of 204 and 60% a PWM peak of 153. In the example
these are the negative peak magnitudes; positive peaks use the exponential cap.
0% produces zero and 100% gives a configured peak of 255. Invalid or
non-finite percentages raise `ValueError`. Defaults preserve PRE=210 and PWM=200
(about 82.35% and 78.43%), matching the original editor. EN=1 and LOAD=decim=0;
4E=0 throughout the triangular legs.

The positive PRE/PWM cap has two pieces over the signed Vf range -60..+60:
it stays at 0% from -60 through -30, then grows exponentially to 100% at +60.
The Y axis is cap, from 0 to 100%:

```python
if Vf <= -30:
    cap_percent = 0
elif Vf >= 60:
    cap_percent = 100
else:
    x = (Vf + 30) / 90
    cap_percent = 100 * x if k == 0 else 100 * (exp(k * x) - 1) / (exp(k) - 1)
```

`k` is the input `cap_growth_rate` (default set by `DEFAULT_CAP_GROWTH_RATE`). Positive values delay growth
until nearer +60; larger positive values make this effect stronger. Negative
values make the cap grow earlier, just after -30. Zero uses the continuous linear
limit, `cap_percent = 100 * x`, only in the second piece. The code uses equivalent numerical formulas to
remain accurate for very small and very large values of k.

Every growth rate gives exactly 0% through Vf=-30 and 100% at Vf=+60. Values below
-60 also stay at 0%; values above +60 stay at 100%. The old absolute-value decay law
has been replaced: +Vf and -Vf generally produce different caps now.

Use the cap function separately, or pass its growth rate to the generator:

```python
from triangular_ramp import calculate_cap_percent, generate_triangular_ramp

cap = calculate_cap_percent(floating_potential=0, cap_growth_rate=3)
dt_us, sequence = generate_triangular_ramp(
    duration_ms=150, floating_potential=0, dead_time_ms=5,
    pre_percent=80, pwm_percent=60, cap_growth_rate=3,
)
```

With k=1, Vf=-30 gives 0%, Vf=-20 gives approximately 6.84% (17/255), and
Vf=0 gives approximately 23.02% (59/255). Each positive peak is the smaller
of its configured magnitude and the calculated cap. The negative half retains
its configured peaks. Duration, PWM4Q and the dead-time settings are unaffected.
Both potential and growth rate must be finite numbers.

The final word always overrides the usual control states with `0x00000000`,
clearing all fields and disabling EN and 4E according to the original register
layout. This replaces the existing last sample, preserving sample count and
duration, including when dead time is zero.
The optional `dead_time_ms` input adds three equal holds: at the
beginning, before the internal negative-to-positive polarity switch, and at the
end. It defaults to zero. In every hold, PRE=PWM=0 and EN=1. A nonzero
`floating_potential` enables PWM4Q by setting 4E=1 in all three holds; with
`floating_potential=0`, 4E remains zero and PWM4Q is not applied. The amplitude is
set by `pwm4q_percent` (0..100, default 0), as a percentage of the maximum
register value 255, rounded to the nearest integer with halfway values rounded
up: 50% gives 128, 100% gives 255. PWM4Q's sign is opposite to the potential:
negative potential gives positive PWM4Q (POL=0), positive potential gives
negative PWM4Q (POL=1), in all three holds. With zero potential, POL stays at 1
in the initial and middle holds and at 0 in the final hold.
Non-finite or invalid potentials and percentages outside 0..100 raise `ValueError`.

`intermittency=0` (default) holds the configured PWM4Q value constant.
`intermittency=1` alternates that value and zero on successive samples, starting
with the configured value in each hold. Each phase lasts `dt_us`; a full on/off
period lasts `2 * dt_us`. 4E stays enabled in both phases. Only integer flags
0 and 1 are accepted. The last sample still overrides every setting with zero.
`duration_ms` specifies the total cycle, including all three holds. The nominal
triangular budget is `duration_ms - 3 * dead_time_ms`. Sampling fits the triangular
legs into the time left after the three realized, quantized holds. For example,
150 ms with three 5 ms holds leaves 135 ms for the triangular portion.
Durations too short for the holds plus eight triangular samples at 1 us are rejected.
Each requested hold is rounded upward to whole `dt_us` intervals, so it is never
shorter than requested and the excess is less than one sample period. Invalid,
negative or non-finite dead times raise `ValueError`.
The potential does not change timing. Its absolute value limits the positive
triangular samples even when dead time is zero; its sign still controls PWM4Q's
opposite polarity during holds. The negative triangular half is unchanged.

Sampling uses four equal legs. Without dead time, samples per leg are
`clamp(round_half_up(duration_ms * 1000 / (4 * 600)), 2, 60)`;
`dt_us` is the requested duration in microseconds divided by the ramp sample
count, rounded to the nearest positive integer (half up). With dead time, the
generator searches the supported 2..60 samples per leg and adjusts integer
`dt_us` jointly with the hold sample count to minimize total-duration error;
ties prefer periods closer to 600 us. Holds are always rounded upward.
The reference of 600 microseconds and the cap of 60 samples per leg are
software defaults taken from the editor, not hardware limits. Thus the output
contains between 8 and 240 ramp samples, plus any dead-time samples,
and the minimum triangular duration is 0.008 ms.
For example, 15 ms produces 24 samples at 625 microseconds, while 150 ms
produces 240 samples at the same interval.

The realized duration is `num_samples * dt_us`, including the holds, as in the
editor. Integer timing can introduce a small difference from the requested
total; the example prints the realized duration. Each hold is at least the
requested dead time and exceeds it by less than one sample period.
Every leg includes its endpoints, so adjacent legs repeat peaks or zero;
polarity switches at zero. Analog values and register words are integers.
The returned string has the same `0xXXXXXXXX, 0xXXXXXXXX, ...` format as the
editor. The function does not import Tkinter, open windows, print or save files.
Invalid, non-finite, zero, negative or too-short durations raise `ValueError`.

Run the executable example to print the sequence and display PRE and PWM together,
PWM4Q in a separate panel, and digital states (POL, EN and 4E). The example uses
a configured PRE peak of 95%, a PWM peak of 90%, Vf=-20, and a 5 ms dead time
per hold, all included in 150 ms total. Negative peaks are -242/-230; both
positive peaks follow the configured cap growth rate.
Legends and axis titles are hidden; Vf titles and tick values remain visible.
The title shows the automatic cap. It shades all three holds,
without a text annotation:

```powershell
python -m pip install matplotlib
python triangular_ramp.py
```

Matplotlib is required only by this example, not when importing and calling
`generate_triangular_ramp`. The plots decode the generated register words,
including the POL sign, and show each sample held for `dt_us` against time in
milliseconds. The vertical values are signed register counts, not volts.
POL is 1 during the negative triangular legs and 0 during the positive legs;
in enabled holds it supplies the opposite sign to the floating potential.
EN stays at 1 until the final sample, where EN and all other fields are zero.
4E is 1 only in the three holds when the potential is nonzero, except for that final sample;
PWM4Q shows the configured percentage and optional on/off pattern during holds,
and is displayed as zero when inactive.
PRE and PWM4Q share register bits 23:16, selected by 4E; the sequence only encodes
the active channel. The plot displays the inactive channel as zero.
Change `duration_ms` in the example block to inspect another cycle duration.

At the bottom of `triangular_ramp.py`, set `floating_potentials` by hand to
either one Vf or a list of values:

```python
floating_potentials = -30.0                       # One waveform.
# floating_potentials = [-30.0, -15.0, 0.0, 15.0]  # Four waveforms.
cap_growth_rate = 1.0  # Try 0 (linear), 3 (later growth), or -3 (earlier growth).
run_example(floating_potentials, cap_growth_rate=cap_growth_rate)
```

For a list or tuple, the example calls `generate_triangular_ramp()` once per Vf
and prints a separate sequence for each value. One window contains a grid of
subfigures, each labeled with its Vf and containing PRE/PWM, PWM4Q and digital
states. The grid uses 1x1, 1x2, 1x3, 2x2, 2x3 or 3x3 according to the number
of values, hiding unused cells. The shared duration, dead time and channel
percentages are set inside `run_example()`. Empty lists and more than nine Vf
values are rejected before any waveform is generated or figure created.
The generator itself still takes one Vf and is unchanged.

To read the standalone generator for the first time, start at
`generate_triangular_ramp()`. Its six numbered steps show the whole recipe.
Then read `_make_triangle()` for a complete triangle, `_make_triangle_leg()` for one straight part, `_make_hold()` for one
pause, and `_encode_sample()` to see how settings become a device instruction.
`_sampling_parameters()` and `_choose_timing_with_holds()` explain the timing
search. `_read_number()` shares the numeric checks and `_decode_sequence()`
reads register words into lists of values for the graphs.
`run_example()` loops over the chosen Vf values; `_plot_example_waveform()`
prints and draws each result. The single-value/vector choice is at the file's end.
The module introduction explains samples, legs, pauses and register words.

### Editor integration

The public `ramp_generator()` function opens the editor and returns
`(dt, sequence)`:

```python
from ramp import ramp_generator

dt, sequence = ramp_generator()
if dt is not None:
    words = sequence.split(",")
```

Closing the window without exporting returns `(None, "")`. After either export,
closing returns the last successfully exported result.

The pure functions can also be used independently:

- `build_ramp(steps, decim)` creates the list of `Step` samples;
- `compute_register(step, decim)` compiles one register word;
- `ramp_to_hex_string(samples, decim)` returns the register string;
- `read_table_csv(path)` and `write_table_csv(path, rows)` implement the CSV
  table format; the optional third `write_table_csv` argument adds the waveform
  name, and `read_waveform_csv(path)` returns `(rows, name)`;
- `parse_ramp_parameters(...)` and `step_from_table_values(...)` provide the
  validation rules used by the interface.

## Code structure

`Step` represents one ramp state. CSV I/O, validation, and ramp-generation
functions are in the first part of `ramp.py` and have no graphical dependency.
`RampGeneratorApp` provides the Tkinter interface: table editing, CSV import
and export, and preview drawing.

To change ramp behavior, modify the pure functions first. To change the user
interface or chart presentation, modify the `_build_*` and `_draw_*` methods
of `RampGeneratorApp`.

## Quick verification

Check the module syntax with:

```powershell
py -3 -m py_compile ramp.py
py -3 -m unittest -v test_ramp
py -3 -B -m unittest -v test_triangular_ramp
```
