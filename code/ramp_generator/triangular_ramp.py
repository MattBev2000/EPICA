"""Create EPICA ramps with small, easy-to-read steps.

Read generate_triangular_ramp() for the main recipe.
Read calculate_cap_percent() for the two-piece cap rule.
Run this file to see the example; importing it does not open a window.

Words used here:
    sample: one instruction for the device
    dt_us: how long one sample lasts, in microseconds
    leg: one straight part of a triangle
    hold / dead time: a pause; PWM4Q may still be active during it
    register word: one number containing all settings for one sample

The sequence is: pause, negative triangle, pause, positive triangle, pause.
All pauses fit INSIDE the requested duration. The final sample turns everything off.
PRE/PWM/PWM4Q values are register counts (0..255), not volts.
Only the plotting example needs Matplotlib; the generator uses the standard library.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from math import exp, expm1, isfinite
import numpy as np


# Think of a register value as a volume knob: 0 is the bottom, 255 is the top.
REGISTER_MAX = 255

# These defaults give the original editor's PRE=210 and PWM=200 peak values.
DEFAULT_PRE_PERCENT = 210 / REGISTER_MAX * 100
DEFAULT_PWM_PERCENT = 200 / REGISTER_MAX * 100

# The displayed Vf range starts at -60. Keep the cap at zero until -30,
# then grow to 100% at +60.
CAP_VF_MIN = -60.0
CAP_VF_START = -30.0
CAP_VF_MAX = 60.0
# Positive: grow later. Negative: grow earlier. Zero: use a straight line.
DEFAULT_CAP_GROWTH_RATE = 0.75

# Aim for roughly one sample every 600 microseconds when choosing timing.
REFERENCE_DT_US = 600

# Each leg needs a start and an end, so it needs at least two samples.
# Sixty is a software choice, not a hardware limit.
MIN_SAMPLES_PER_LEG = 2
MAX_SAMPLES_PER_LEG = 60
TRIANGLE_LEG_COUNT = 4
DEAD_TIME_COUNT = 3

# Trying again helps because rounding a pause can change the best sample period.
MAX_TIMING_ATTEMPTS = 16

def _read_number(value: float, error_message: str) -> Decimal:
    """Read a finite number, or explain which input is wrong.

    Decimal reads the written value without adding binary rounding errors.
    We use it for times and percentages that later become whole numbers.
    """
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(error_message) from error
    if not number.is_finite():
        raise ValueError(error_message)
    return number


def _round_half_up(value: Decimal) -> int:
    """Round to a whole number; for example, 2.5 becomes 3."""
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def _hold_sample_count(dead_time_us: Decimal, sample_period_us: int) -> int:
    """Count how many whole samples a pause needs.

    Round UP: if a pause needs 2.1 samples, give it 3, not 2.
    That way the pause is never shorter than requested.
    """
    samples_needed = dead_time_us / sample_period_us
    return int(samples_needed.to_integral_value(rounding=ROUND_CEILING))


def _choose_timing_with_holds(
    total_time_us: Decimal, dead_time_us: Decimal,
) -> tuple[int, int, int]:
    """Try different sample sizes and keep the best timing recipe.

    Return (sample period, samples per leg, samples per pause).
    All times in this function are in microseconds.

    We compare recipes in this order:
        1. Which total time is closest to the requested time?
        2. If tied, which period is closest to 600 microseconds?
        3. If still tied, which recipe has more samples per leg?
    """
    time_for_triangles_us = total_time_us - DEAD_TIME_COUNT * dead_time_us

    best_score = None
    best_timing = None

    for samples_per_leg in range(MIN_SAMPLES_PER_LEG, MAX_SAMPLES_PER_LEG + 1):
        # First guess: divide the time for triangles into equally long samples.
        triangle_sample_count = TRIANGLE_LEG_COUNT * samples_per_leg
        sample_period_us = max(1, _round_half_up(time_for_triangles_us / triangle_sample_count))

        # Remember old guesses so that we do not go around in circles.
        tried_periods = set()

        for _attempt in range(MAX_TIMING_ATTEMPTS):
            if sample_period_us in tried_periods:
                break
            tried_periods.add(sample_period_us)

            # A guess can miss by one microsecond, so try its neighbors too.
            nearby_periods = (
                max(1, sample_period_us - 1),
                sample_period_us,
                sample_period_us + 1,
            )
            for candidate_period_us in nearby_periods:
                samples_per_hold = _hold_sample_count(dead_time_us, candidate_period_us)
                total_samples = triangle_sample_count + DEAD_TIME_COUNT * samples_per_hold
                actual_time_us = total_samples * candidate_period_us

                # Python compares the first number, then the second, then the third.
                # The minus sign makes a larger sample count win the last tie.
                score = (
                    abs(actual_time_us - total_time_us),
                    abs(candidate_period_us - REFERENCE_DT_US),
                    -samples_per_leg,
                )
                if best_score is None or score < best_score:
                    best_score = score
                    best_timing = (candidate_period_us, samples_per_leg, samples_per_hold)

            # Recalculate the guess now that the pauses have whole sample counts.
            samples_per_hold = _hold_sample_count(dead_time_us, sample_period_us)
            total_samples = triangle_sample_count + DEAD_TIME_COUNT * samples_per_hold
            sample_period_us = max(1, _round_half_up(total_time_us / total_samples))

    # The checked input always allows at least one recipe, so this is not None.
    return best_timing


def _sampling_parameters(duration_ms: float, dead_time_ms: float = 0.0) -> tuple[int, int, int]:
    """Return (dt_us, samples_per_leg, samples_per_hold).

    The total duration includes all three holds. One millisecond is 1000 us.
    Each leg needs at least two samples, each lasting at least one microsecond.
    """
    duration_error = "duration_ms must be a finite positive number."
    total_us = _read_number(duration_ms, duration_error) * 1000
    if total_us <= 0:
        raise ValueError(duration_error)
    if total_us < TRIANGLE_LEG_COUNT * MIN_SAMPLES_PER_LEG:
        raise ValueError("duration_ms must be at least 0.008 ms (8 samples at 1 us).")

    dead_error = "dead_time_ms must be a finite nonnegative number."
    dead_us = _read_number(dead_time_ms, dead_error) * 1000
    if dead_us < 0:
        raise ValueError(dead_error)

    # At dt=1 us, round each hold UP and leave eight samples for the triangles.
    shortest_hold_us = dead_us.to_integral_value(rounding=ROUND_CEILING)
    minimum_us = TRIANGLE_LEG_COUNT * MIN_SAMPLES_PER_LEG + DEAD_TIME_COUNT * shortest_hold_us
    if total_us < minimum_us:
        raise ValueError("duration_ms must fit three dead times and at least 8 us of triangular samples.")

    if dead_us > 0:
        return _choose_timing_with_holds(total_us, dead_us)

    # With no holds, choose a leg size near the 600 us reference period.
    ideal_count = total_us / (TRIANGLE_LEG_COUNT * REFERENCE_DT_US)
    samples_per_leg = max(MIN_SAMPLES_PER_LEG, _round_half_up(ideal_count))
    samples_per_leg = min(MAX_SAMPLES_PER_LEG, samples_per_leg)
    dt_us = max(1, _round_half_up(total_us / (TRIANGLE_LEG_COUNT * samples_per_leg)))
    return dt_us, samples_per_leg, 0


def _dead_time_sample_count(dead_time_ms: float, dt_us: int) -> int:
    """Count the samples in one pause, rounding UP so it is never too short."""
    message = "dead_time_ms must be a finite nonnegative number."
    dead_us = _read_number(dead_time_ms, message) * 1000
    if dead_us < 0:
        raise ValueError(message)
    return _hold_sample_count(dead_us, dt_us)


def _percentage_to_register(value: float, parameter_name: str) -> int:
    """Change 0..100% into 0..255. For example, 50% becomes 128."""
    message = f"{parameter_name} must be a finite number between 0 and 100."
    percentage = _read_number(value, message)
    if not 0 <= percentage <= 100:
        raise ValueError(message)
    return _round_half_up(percentage * REGISTER_MAX / 100)


def calculate_cap_percent(
    floating_potential: float, cap_growth_rate: float = DEFAULT_CAP_GROWTH_RATE,
) -> float:
    """Return the positive-half cap, in percent.

    Part 1: Vf <= -30 -> 0%.
    Part 2: -30 < Vf < 60 -> an increasing exponential.
    Vf >= 60 -> 100%.

    In part 2, x=(Vf+30)/90 and k=cap_growth_rate:
        cap = 100 * (exp(k*x)-1) / (exp(k)-1)
    Positive k delays growth; negative k makes it grow earlier.
    k=0 uses a straight line. The flat part never changes.
    """
    message = "floating_potential and cap_growth_rate must be finite numbers."
    potential = _read_number(floating_potential, message)
    try:
        growth_rate = float(_read_number(cap_growth_rate, message))
    except OverflowError as error:
        raise ValueError(message) from error
    if not isfinite(growth_rate):
        raise ValueError(message)

    if potential <= CAP_VF_START:
        return 0.0
    if potential >= CAP_VF_MAX:
        return 100.0

    # Turn -30..60 into a position between 0 and 1.
    position = (float(potential) - CAP_VF_START) / (CAP_VF_MAX - CAP_VF_START)
    if growth_rate == 0:
        return 100 * position

    # expm1(z) means exp(z)-1. It is accurate even when z is close to zero.
    # These are two safe ways to write the same exponential formula.
    if growth_rate > 0:
        numerator = -expm1(-growth_rate * position)
        denominator = -expm1(-growth_rate)
        fraction = exp(growth_rate * (position - 1)) * numerator / denominator
    else:
        fraction = expm1(growth_rate * position) / expm1(growth_rate)
    return max(0.0, min(100.0, 100 * fraction))


def _encode_sample(
    polarity: int, pre: int = 0, pwm: int = 0,
    pwm4q: int = 0, pwm4q_enabled: int = 0,
) -> str:
    """Pack one instruction into the original EPICA register layout.

    This helper is called only with checked values.
    EN (the main enable bit) is 1 here. The final off instruction is added later.

    A 32-bit word has numbered places for each setting:
        bit 31     : POL, 0 for positive or 1 for negative
        bit 26     : 4E, 1 selects PWM4Q instead of PRE
        bit 24     : EN, 1 enables the output
        bits 23..16: PRE or PWM4Q value, depending on 4E
        bits 15..8 : PWM value
        other bits : zero, including LOAD and decim
    """
    if pwm4q_enabled:
        preregulation_value = pwm4q
    else:
        preregulation_value = pre

    # << moves a number into its assigned bit positions.
    # | combines the settings into one number without changing their positions.
    register_word = (
        (polarity << 31)
        | (pwm4q_enabled << 26)
        | (1 << 24)
        | (preregulation_value << 16)
        | (pwm << 8)
    )

    # 08X writes exactly eight hexadecimal digits, with leading zeros if needed.
    return f"0x{register_word:08X}"


def _make_hold(
    sample_count: int, potential: Decimal, pwm4q_value: int,
    intermittency: int, default_polarity: int,
) -> list[str]:
    """Build one pause. PRE and PWM are zero; PWM4Q may still be active.

    A nonzero potential enables PWM4Q with the opposite sign.
    With zero potential, use the supplied default polarity and keep PWM4Q off.
    If intermittency is 1, use value, zero, value, zero, ... starting at value.
    The 4E enable bit stays on during both phases of that pattern.
    """
    pwm4q_enabled = int(potential != 0)
    if pwm4q_enabled:
        # A positive potential needs a negative PWM4Q value, so POL must be 1.
        hold_polarity = int(potential > 0)
    else:
        hold_polarity = default_polarity

    instructions = []
    for sample_index in range(sample_count):
        # Even positions are 0, 2, 4, ...; % 2 is zero at those positions.
        is_on_sample = intermittency == 0 or sample_index % 2 == 0
        if pwm4q_enabled and is_on_sample:
            sample_value = pwm4q_value
        else:
            sample_value = 0

        instruction = _encode_sample(
            polarity=hold_polarity,
            pwm4q=sample_value,
            pwm4q_enabled=pwm4q_enabled,
        )
        instructions.append(instruction)
    return instructions


def _make_triangle_leg(
    polarity: int, growing: bool, sample_count: int, pre_peak: int, pwm_peak: int,
) -> list[str]:
    """Build one straight part, either zero-to-peak or peak-to-zero.

    PRE and PWM are positive magnitudes here; POL supplies their sign.
    growing describes the magnitude: a growing negative leg goes further below 0.
    Both endpoints are included, just like in the original editor.
    """
    instructions = []
    last_index = sample_count - 1

    for sample_index in range(sample_count):
        if growing:
            progress = sample_index
        else:
            progress = last_index - sample_index

        # progress / last_index is the fraction of the peak for this sample.
        # // keeps only the whole-number part because the device needs integers.
        pre_value = pre_peak * progress // last_index
        pwm_value = pwm_peak * progress // last_index
        instruction = _encode_sample(polarity=polarity, pre=pre_value, pwm=pwm_value)
        instructions.append(instruction)
    return instructions


def _make_triangle(polarity: int, sample_count: int, pre_peak: int, pwm_peak: int) -> list[str]:
    """Join two legs: zero -> peak -> zero, keeping the chosen sign."""
    going_out = _make_triangle_leg(
        polarity=polarity, growing=True, sample_count=sample_count,
        pre_peak=pre_peak, pwm_peak=pwm_peak,
    )
    coming_back = _make_triangle_leg(
        polarity=polarity, growing=False, sample_count=sample_count,
        pre_peak=pre_peak, pwm_peak=pwm_peak,
    )
    return going_out + coming_back


def generate_triangular_ramp(
    duration_ms: float, floating_potential: float, dead_time_ms: float = 0.0,
    pwm4q_percent: float = 0.0, intermittency: int = 0,
    pre_percent: float = DEFAULT_PRE_PERCENT, pwm_percent: float = DEFAULT_PWM_PERCENT,
    cap_growth_rate: float = DEFAULT_CAP_GROWTH_RATE,
) -> tuple[int, str]:
    """Make a ramp and return (dt_us, sequence), without printing or plotting.

    Inputs:
        duration_ms: Whole cycle in milliseconds, INCLUDING all three pauses.
        floating_potential: Vf. Its sign chooses the opposite PWM4Q sign during
            pauses. Its value also sets the positive PRE/PWM cap.
        dead_time_ms: Minimum length of EACH pause, in milliseconds.
        pwm4q_percent: PWM4Q magnitude during pauses, from 0 to 100% of 255.
            Zero Vf disables PWM4Q; otherwise its sign is opposite to Vf.
        intermittency: 0 keeps PWM4Q steady; 1 alternates value and zero each
            sample, restarting with the set value at the start of every pause.
        pre_percent: PRE peak, from 0 to 100% of 255. Default gives 210.
        pwm_percent: PWM peak, from 0 to 100% of 255. Default gives 200.
        cap_growth_rate: Shape of the positive-half cap. Positive grows later,
            negative grows earlier, zero is linear. Default is set at the top.

    The negative half uses your configured peaks. The positive half uses the
    smaller of those peaks and calculate_cap_percent(Vf, cap_growth_rate).
    The cap is 0% through Vf=-30, then grows to 100% at Vf=60.

    The returned sequence contains hexadecimal instructions, separated by commas.
    Each sample lasts dt_us MICROSECONDS. Actual duration is sample_count*dt_us/1000
    milliseconds; whole-number timing can make it slightly different from requested.
    Pauses are rounded UP. The very last sample always clears all bits to zero,
    without adding a sample. Invalid inputs raise ValueError.
    """
    # 1. Find the timing, including the three pauses.
    dt_us, samples_per_leg, samples_per_hold = _sampling_parameters(duration_ms, dead_time_ms)

    # 2. Check inputs and turn percentages into whole register values.
    pre_peak = _percentage_to_register(pre_percent, "pre_percent")
    pwm_peak = _percentage_to_register(pwm_percent, "pwm_percent")
    pwm4q_value = _percentage_to_register(pwm4q_percent, "pwm4q_percent")
    if not isinstance(intermittency, int) or intermittency not in (0, 1):
        raise ValueError("intermittency must be 0 or 1.")
    potential = _read_number(floating_potential, "floating_potential must be a finite number.")

    # 3. Calculate the positive cap. A cap never increases a configured peak.
    cap_percent = calculate_cap_percent(potential, cap_growth_rate)
    cap_value = _percentage_to_register(cap_percent, "positive_limit_percent")
    positive_pre_peak = min(pre_peak, cap_value)
    positive_pwm_peak = min(pwm_peak, cap_value)

    # 4. Build both triangles. Only the positive one uses the capped peaks.
    negative_triangle = _make_triangle(
        polarity=1, sample_count=samples_per_leg, pre_peak=pre_peak, pwm_peak=pwm_peak,
    )
    positive_triangle = _make_triangle(
        polarity=0, sample_count=samples_per_leg,
        pre_peak=positive_pre_peak, pwm_peak=positive_pwm_peak,
    )

    # 5. Put pauses around the triangles. With nonzero Vf, all pauses use
    # PWM4Q's opposite sign. With zero Vf, the default pause signs are 1 and 0.
    first_hold = _make_hold(samples_per_hold, potential, pwm4q_value, intermittency, default_polarity=1)
    last_hold = _make_hold(samples_per_hold, potential, pwm4q_value, intermittency, default_polarity=0)
    instructions = first_hold + negative_triangle + first_hold + positive_triangle + last_hold

    # 6. Switch everything off in the last sample, then return the result.
    instructions[-1] = "0x00000000"
    return dt_us, ", ".join(instructions)


def _decode_sequence(sequence: str) -> dict[str, list[int]]:
    """Read the generated words into named lists, ready for a graph.

    PRE, PWM and PWM4Q are signed register counts. Digital states are 0 or 1.
    PRE/PWM4Q share one field, so the inactive channel is shown as zero.
    """
    values = {name: [] for name in ("PRE", "PWM", "PWM4Q", "POL", "EN", "4E")}
    for text in sequence.split(", "):
        word = int(text, 16)
        # >> moves bits down; & keeps only the bits that belong to a setting.
        polarity = (word >> 31) & 1
        enabled = (word >> 24) & 1
        pwm4q_enabled = (word >> 26) & 1
        sign = -1 if polarity else 1
        shared_value = sign * ((word >> 16) & 255)

        values["PRE"].append(0 if pwm4q_enabled else shared_value)
        values["PWM4Q"].append(shared_value if pwm4q_enabled else 0)
        values["PWM"].append(sign * ((word >> 8) & 255))
        values["POL"].append(polarity)
        values["EN"].append(enabled)
        values["4E"].append(pwm4q_enabled)
    return values


def _plot_example_waveform(
    subfigure, floating_potential: float, dead_time_ms: float,
    pre_percent: float, pwm_percent: float, dt_us: int, sequence: str,
    cap_growth_rate: float,
) -> None:
    """Print one sequence and draw it in one cell of the figure's grid."""
    values = _decode_sequence(sequence)
    sample_count = len(values["PWM"])
    total_ms = sample_count * dt_us / 1000
    hold_samples = _dead_time_sample_count(dead_time_ms, dt_us)
    hold_ms = hold_samples * dt_us / 1000
    triangle_ms = total_ms - DEAD_TIME_COUNT * hold_ms
    middle_start_ms = hold_ms + triangle_ms / 2
    cap_percent = calculate_cap_percent(floating_potential, cap_growth_rate)

    print(f"\nWaveform for Vf = {floating_potential:g}")
    print(f"Sample period: {dt_us} us | samples: {sample_count}")
    print(f"Actual cycle duration: {total_ms:g} ms | each pause: {hold_ms:g} ms")
    print(f"Configured PRE: {pre_percent:g}% | PWM: {pwm_percent:g}%")
    print(f"Positive-half cap: {cap_percent:.3f}%")
    print(f"Register sequence: {sequence}")

    # One extra time point shows the full duration of the last sample.
    time_ms = [index * dt_us / 1000 for index in range(sample_count + 1)]
    axes = subfigure.subplots(3, 1, sharex=True)

    # PRE and PWM share the top graph; PWM4Q has the middle graph.
    for name, axis, color in (
        ("PRE", axes[0], "tab:blue"),
        ("PWM", axes[0], "tab:red"),
        ("PWM4Q", axes[1], "tab:purple"),
    ):
        curve = values[name]
        axis.step(time_ms, curve + [curve[-1]], where="post", color=color, label=name)
    for axis in axes[:2]:
        axis.axhline(0, color="gray", linewidth=0.8)
        axis.set_ylim(-255, 255)
        axis.grid(True, alpha=0.3)

    # Digital offsets separate the lines visually; the real states are still 0/1.
    for name, offset, color in (("POL", 4, "tab:green"), ("EN", 2, "tab:orange"), ("4E", 0, "tab:brown")):
        curve = [offset + value for value in values[name]]
        axes[2].step(time_ms, curve + [curve[-1]], where="post", color=color, label=name)
    axes[2].set_yticks([0, 1, 2, 3, 4, 5], ["4E=0", "4E=1", "EN=0", "EN=1", "POL=0 (+)", "POL=1 (-)"])
    axes[2].set_ylim(-0.3, 5.3)
    axes[2].set_xlim(0, total_ms)
    axes[2].grid(True, alpha=0.3)

    # Yellow bands mark the three pauses. No legends or axis titles are added.
    if hold_samples:
        holds = ((0, hold_ms), (middle_start_ms, middle_start_ms + hold_ms), (total_ms - hold_ms, total_ms))
        for axis in axes:
            for start_ms, end_ms in holds:
                axis.axvspan(start_ms, end_ms, color="gold", alpha=0.25)
    subfigure.suptitle(
        f"Vf = {floating_potential:g} | positive cap = {cap_percent:.2f}%\n"
        f"Actual {total_ms:g} ms | {sample_count} samples | dt = {dt_us} us",
        fontsize=10,
    )


def run_example(
    floating_potentials: float | list[float] | tuple[float, ...] = -30.0,
    cap_growth_rate: float = DEFAULT_CAP_GROWTH_RATE,
) -> None:
    """Generate and plot one waveform for each Vf that you choose.

    floating_potentials may be one number, such as -30.0, or a list/tuple,
    such as [-30.0, -15.0, 0.0, 15.0]. The list must not be empty.
    Each Vf gets its own sequence and its own subfigure, labeled with that Vf.
    All subfigures share one window, in a grid no larger than 3 rows by 3 columns.
    More than nine values are rejected before generating or plotting anything.
    All other example settings below are shared by the waveforms.

    We call generate_triangular_ramp() once for each number.
    Importing the module runs no example or plot.
    """
    # Put a single number in a list too, so both cases follow the same steps.
    if isinstance(floating_potentials, (list, tuple)):
        potential_values = list(floating_potentials)
    else:
        potential_values = [floating_potentials]
    if not potential_values:
        raise ValueError("floating_potentials must contain at least one value.")
    if len(potential_values) > 9:
        raise ValueError("At most 9 Vf values are allowed. No waveforms have been generated.")

    try:
        import matplotlib.pyplot as plt
    except ModuleNotFoundError as error:
        if error.name != "matplotlib":
            raise
        raise SystemExit("The plotting example requires Matplotlib: python -m pip install matplotlib") from error

    # Change these shared settings by hand. Times here are in milliseconds.
    duration_ms = 200.0             # Whole trip, including all three pauses.
    dead_time_ms = 5.0               # Length of one pause; there are three pauses.
    intermittency = 0                # 0 = steady PWM4Q; 1 = value/zero/value/zero.
    pwm4q_percent = 5.0              # PWM4Q size during pauses, from 0 to 100%.
    pre_percent = 90.0               # PRE peak before the automatic positive cap.
    pwm_percent = 95.0               # PWM peak before the automatic positive cap.

    # First generate all the waveforms. The generator still receives ONE Vf.
    waveforms = []
    for floating_potential in potential_values:
        dt_us, sequence = generate_triangular_ramp(
            duration_ms=duration_ms,
            floating_potential=floating_potential,
            dead_time_ms=dead_time_ms,
            pwm4q_percent=pwm4q_percent,
            intermittency=intermittency,
            pre_percent=pre_percent,
            pwm_percent=pwm_percent,
            cap_growth_rate=cap_growth_rate,
        )
        waveforms.append((floating_potential, dt_us, sequence))

    # Choose the grid: 1..3 values fit on one row, 4 use 2x2,
    # 5..6 use 2x3, and 7..9 use 3x3. No dimension can exceed three.
    waveform_count = len(waveforms)
    if waveform_count <= 3:
        columns = waveform_count
    elif waveform_count == 4:
        columns = 2
    else:
        columns = 3
    rows = (waveform_count + columns - 1) // columns

    # One main figure contains all the smaller figures, like boxes on a shelf.
    figure_size = (11, 8) if waveform_count == 1 else (6 * columns, 5.5 * rows)
    figure = plt.figure(figsize=figure_size, layout="constrained")
    subfigures = figure.subfigures(rows, columns, squeeze=False, wspace=0.04, hspace=0.06)
    figure.suptitle(
        f"Waveforms for {waveform_count} Vf value(s) | requested total {duration_ms:g} ms\n"
        f"Includes 3 x {dead_time_ms:g} ms holds | cap growth rate = {cap_growth_rate:g}"
    )

    # Read the grid from left to right, then move to the next row.
    for index, (floating_potential, dt_us, sequence) in enumerate(waveforms):
        row = index // columns
        column = index % columns
        _plot_example_waveform(
            subfigure=subfigures[row, column],
            floating_potential=floating_potential,
            dead_time_ms=dead_time_ms,
            pre_percent=pre_percent,
            pwm_percent=pwm_percent,
            dt_us=dt_us,
            sequence=sequence,
            cap_growth_rate=cap_growth_rate,
        )

    # Hide spare cells, for example the last two cells when there are seven Vf.
    for index in range(waveform_count, rows * columns):
        subfigures[index // columns, index % columns].set_visible(False)

    # Show just one window containing every waveform.
    plt.show()


# Python runs this part only when this file is started directly.
# Choose ONE of the following inputs by hand. A number makes one waveform;
# a list makes one waveform per value, in the same order as the list.
if __name__ == "__main__":
    floating_potentials = np.linspace(-30, 60, 9).tolist()

    try:
        run_example(floating_potentials)
    except ValueError as error:
        # Stop with a clear message instead of opening a partial plot.
        raise SystemExit(str(error)) from None
