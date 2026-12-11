"""Checks for timing, shape, encoding and independence from the GUI."""

import subprocess
import sys
import unittest
from pathlib import Path

from triangular_ramp import _percentage_to_register, _sampling_parameters, calculate_cap_percent, generate_triangular_ramp


class TriangularRampTests(unittest.TestCase):
    def test_cap_endpoints_bounds_and_monotonic_growth(self):
        for rate in (-1e308, -5, -1e-12, 0, 1e-12, 1, 5, 1e308):
            with self.subTest(growth_rate=rate):
                self.assertEqual(calculate_cap_percent(-60, rate), 0)
                self.assertEqual(calculate_cap_percent(-45, rate), 0)
                self.assertEqual(calculate_cap_percent(-30, rate), 0)
                self.assertEqual(calculate_cap_percent(60, rate), 100)
                self.assertEqual(calculate_cap_percent(-100, rate), 0)
                self.assertEqual(calculate_cap_percent(100, rate), 100)
                caps = [calculate_cap_percent(vf, rate) for vf in range(-60, 61)]
                self.assertEqual(caps, sorted(caps))
                self.assertTrue(all(0 <= cap <= 100 for cap in caps))
        self.assertAlmostEqual(calculate_cap_percent(0, 0), 100 / 3)
        self.assertEqual(calculate_cap_percent(-30, 0), 0)
        self.assertEqual(calculate_cap_percent(15, 0), 50)
        self.assertGreater(calculate_cap_percent(15, -3), 50)
        self.assertLess(calculate_cap_percent(15, 3), 50)
        self.assertGreater(calculate_cap_percent(-30 + 1e-6, 1), 0)

    def test_flat_cap_removes_positive_triangle_but_preserves_negative_triangle(self):
        _, reference = generate_triangular_ramp(150, 60)
        reference_words = reference.split(", ")
        for potential in (-60, -45, -30):
            for rate in (-3, 0, 3):
                with self.subTest(potential=potential, rate=rate):
                    dt, sequence = generate_triangular_ramp(150, potential, cap_growth_rate=rate)
                    words = sequence.split(", ")
                    self.assertEqual(dt, 625)
                    self.assertEqual(len(words), len(reference_words))
                    self.assertEqual(words[:120], reference_words[:120])
                    self.assertTrue(all(int(word, 16) & 0x00FFFF00 == 0 for word in words[120:]))
                    self.assertEqual(words[-1], "0x00000000")

    def test_growth_rate_changes_only_positive_triangular_samples(self):
        _, baseline = generate_triangular_ramp(150, -20, 5, 50, 1, cap_growth_rate=0)
        baseline_words = baseline.split(", ")
        peaks = []
        for rate in (-3, 0, 3):
            dt, sequence = generate_triangular_ramp(150, -20, 5, 50, 1, cap_growth_rate=rate)
            words = sequence.split(", ")
            self.assertEqual(dt, 625)
            self.assertEqual(len(words), len(baseline_words))
            self.assertEqual(words[:124], baseline_words[:124])
            self.assertEqual(words[232:], baseline_words[232:])
            peaks.append(max((int(word, 16) >> 16) & 255 for word in words[124:232]))
        self.assertGreater(peaks[0], peaks[1])
        self.assertGreater(peaks[1], peaks[2])

    def test_invalid_cap_inputs(self):
        for value in (float("nan"), float("inf"), "bad", None, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculate_cap_percent(value)
            with self.subTest(rate=value), self.assertRaises(ValueError):
                generate_triangular_ramp(150, 0, cap_growth_rate=value)

    def test_pwm4q_percentage_conversion(self):
        for percentage, expected in ((0, 0), (25, 64), (50, 128), (100, 255), (0.1, 0)):
            with self.subTest(percentage=percentage):
                self.assertEqual(_percentage_to_register(percentage, "pwm4q_percent"), expected)
        for percentage in (-1, 101, float("nan"), float("inf"), "bad", None, True):
            with self.subTest(percentage=percentage), self.assertRaises(ValueError):
                _percentage_to_register(percentage, "pwm4q_percent")

    def test_pre_pwm_percentages_set_both_signed_peaks_and_preserve_holds(self):
        _, baseline = generate_triangular_ramp(150, 60, 5, 50, 1)
        baseline_words = [int(value, 16) for value in baseline.split(", ")]
        for pre_percent, pwm_percent, pre_peak, pwm_peak in (
            (0, 100, 0, 255), (100, 0, 255, 0), (80, 60, 204, 153), (50, 25, 128, 64),
        ):
            with self.subTest(pre_percent=pre_percent, pwm_percent=pwm_percent):
                dt, sequence = generate_triangular_ramp(
                    150, 60, 5, 50, 1, pre_percent=pre_percent, pwm_percent=pwm_percent,
                )
                words = [int(value, 16) for value in sequence.split(", ")]
                self.assertEqual(dt, 625)
                self.assertEqual(len(words), 240)
                self.assertEqual(words[:8], baseline_words[:8])
                self.assertEqual(words[116:124], baseline_words[116:124])
                self.assertEqual(words[232:], baseline_words[232:])
                for start, stop, polarity in ((8, 116, 1), (124, 232, 0)):
                    ramp_words = words[start:stop]
                    self.assertTrue(all(word >> 31 == polarity for word in ramp_words))
                    self.assertEqual(max((word >> 16) & 255 for word in ramp_words), pre_peak)
                    self.assertEqual(max((word >> 8) & 255 for word in ramp_words), pwm_peak)
                    self.assertEqual(ramp_words[0] & 0xFFFF00, 0)
                    self.assertEqual(ramp_words[-1] & 0xFFFF00, 0)
                self.assertEqual(words[-1], 0)

    def test_invalid_pre_pwm_percentages(self):
        for parameter in ("pre_percent", "pwm_percent"):
            for value in (-1, 101, float("nan"), float("inf"), "bad", None, True):
                with self.subTest(parameter=parameter, value=value), self.assertRaisesRegex(ValueError, parameter):
                    generate_triangular_ramp(150, 0, **{parameter: value})

    def test_default_peaks_and_register_layout(self):
        dt, sequence = generate_triangular_ramp(150, -20, cap_growth_rate=1)
        words = [int(word, 16) for word in sequence.split(", ")]
        self.assertEqual(dt, 625)
        self.assertEqual(len(words), 240)
        self.assertEqual(dt * len(words), 150_000)
        self.assertEqual(words[0], 0x81000000)
        self.assertEqual(words[59], 0x81D2C800)
        self.assertEqual(words[60], 0x81D2C800)
        self.assertEqual(words[119], 0x81000000)
        self.assertEqual(words[120], 0x01000000)
        self.assertEqual(words[179], 0x01111100)  # Second-piece exponential at Vf=-20 rounds to 17
        self.assertEqual(words[-1], 0x00000000)
        for word in words:
            self.assertEqual(word & 0x7E0000FF, 0)  # decim, LOAD, 4E, bit 25, low byte
        self.assertTrue(all((word >> 24) & 1 for word in words[:-1]))

    def test_duration_changes_timing_and_sample_count(self):
        counts = []
        for duration in (0.008, 1, 10, 15, 150, 1000, 123.456):
            with self.subTest(duration=duration):
                dt, sequence = generate_triangular_ramp(duration, 60)
                samples = sequence.split(", ")
                counts.append(len(samples))
                self.assertIsInstance(dt, int)
                self.assertGreaterEqual(dt, 1)
                self.assertEqual(len(samples) % 4, 0)
                self.assertLessEqual(len(samples), 240)
                self.assertLessEqual(abs(dt * len(samples) - duration * 1000), len(samples) / 2 + 1e-8)
                per_leg = len(samples) // 4
                for leg in range(4):
                    words = [int(word, 16) for word in samples[leg * per_leg:(leg + 1) * per_leg]]
                    self.assertTrue(all(word >> 31 == int(leg < 2) for word in words))
                    for shift, peak in ((16, 210), (8, 200)):
                        values = [(word >> shift) & 255 for word in words]
                        self.assertEqual(values, sorted(values, reverse=bool(leg % 2)))
                        self.assertEqual(set((values[0], values[-1])), {0, peak})
        self.assertGreater(len(set(counts)), 1)

    def test_signed_potential_controls_cap_without_changing_negative_half(self):
        _, negative_vf = generate_triangular_ramp(150, -60)
        _, positive_vf = generate_triangular_ramp(150, 60)
        negative_words = negative_vf.split(", ")
        positive_words = positive_vf.split(", ")
        self.assertEqual(negative_words[:120], positive_words[:120])
        self.assertNotEqual(negative_words[120:], positive_words[120:])

    def test_exponential_cap_limits_only_positive_pre_pwm(self):
        _, baseline = generate_triangular_ramp(150, 0, 5, 50, 1, pre_percent=80, pwm_percent=60)
        baseline_words = [int(value, 16) for value in baseline.split(", ")]
        # Known values for the normalized exponential with growth rate 1.
        for potential, cap in (
            (-60, 0), (-40, 0), (-30, 0), (-20, 17), (0, 59), (20, 110), (40, 175),
            (60, 255), (-10000, 0), (10000, 255),
        ):
            with self.subTest(potential=potential):
                dt, sequence = generate_triangular_ramp(
                    150, potential, 5, 50, 1, pre_percent=80, pwm_percent=60, cap_growth_rate=1,
                )
                words = [int(value, 16) for value in sequence.split(", ")]
                self.assertEqual(dt, 625)
                self.assertEqual(len(words), 240)
                self.assertEqual(words[8:116], baseline_words[8:116])
                for shift, configured_peak in ((16, 204), (8, 153)):
                    values = [(word >> shift) & 255 for word in words[124:232]]
                    self.assertEqual(max(values), min(configured_peak, cap))
                    self.assertEqual(values[:54], sorted(values[:54]))
                    self.assertEqual(values[54:], sorted(values[54:], reverse=True))
                    self.assertEqual((values[0], values[-1]), (0, 0))
                self.assertEqual(words[-1], 0)

    def test_exponential_limit_never_increases_low_configured_peaks(self):
        _, sequence = generate_triangular_ramp(150, -20, pre_percent=1, pwm_percent=2, cap_growth_rate=1)
        words = [int(value, 16) for value in sequence.split(", ")]
        self.assertEqual(max((word >> 16) & 255 for word in words[120:]), 3)
        self.assertEqual(max((word >> 8) & 255 for word in words[120:]), 5)

    def test_nonzero_potential_enables_pwm4q_only_in_all_three_holds(self):
        baseline_dt, baseline = generate_triangular_ramp(150, 0, 5)
        baseline_words = [int(value, 16) for value in baseline.split(", ")]
        hold_indices = set(range(8)) | set(range(116, 124)) | set(range(232, 240))
        for potential in (0, -0.0, -20, 20, 0.001):
            with self.subTest(floating_potential=potential):
                dt, sequence = generate_triangular_ramp(150, potential, 5)
                words = [int(value, 16) for value in sequence.split(", ")]
                self.assertEqual(dt, baseline_dt)
                self.assertEqual(len(words), len(baseline_words))
                for index, word in enumerate(words):
                    if 124 <= index < 232:
                        continue  # Positive PRE/PWM are covered by the exponential-limit tests.
                    enabled = int(potential != 0 and index in hold_indices and index != len(words) - 1)
                    expected = baseline_words[index]
                    if enabled:
                        expected = (expected & ~(1 << 31)) | (int(potential > 0) << 31) | (1 << 26)
                    self.assertEqual(word, expected)
                    if index in hold_indices:
                        self.assertEqual(word & 0x00FFFF00, 0)

    def test_pwm4q_amplitude_sign_and_intermittency_in_all_holds(self):
        holds = (range(0, 8), range(116, 124), range(232, 240))
        for potential in (-20, 20, 0):
            _, reference = generate_triangular_ramp(150, potential, 5)
            original_words = [int(value, 16) for value in reference.split(", ")]
            for percentage, register_value in ((0, 0), (50, 128), (100, 255)):
                for mode in (0, 1):
                    with self.subTest(potential=potential, percentage=percentage, mode=mode):
                        dt, sequence = generate_triangular_ramp(150, potential, 5, percentage, mode)
                        words = [int(value, 16) for value in sequence.split(", ")]
                        self.assertEqual(dt, 625)
                        self.assertEqual(len(words), 240)
                        for sample_indices in holds:
                            for local_index, index in enumerate(sample_indices):
                                word = words[index]
                                if index == len(words) - 1:
                                    self.assertEqual(word, 0)
                                    continue
                                enabled = int(potential != 0)
                                on_sample = mode == 0 or local_index % 2 == 0
                                magnitude = register_value if enabled and on_sample else 0
                                self.assertEqual((word >> 26) & 1, enabled)
                                self.assertEqual((word >> 16) & 255, magnitude)
                                self.assertEqual((word >> 8) & 255, 0)
                                if enabled:
                                    self.assertEqual(word >> 31, int(potential > 0))
                        self.assertEqual(words[8:116], original_words[8:116])
                        self.assertEqual(words[124:232], original_words[124:232])

    def test_invalid_new_inputs(self):
        for percentage in (-1, 101, float("nan"), float("inf"), "bad", None):
            with self.subTest(percentage=percentage), self.assertRaises(ValueError):
                generate_triangular_ramp(150, -20, 5, percentage, 0)
        for mode in (-1, 2, 0.5, "1", None, float("nan")):
            with self.subTest(intermittency=mode), self.assertRaises(ValueError):
                generate_triangular_ramp(150, -20, 5, 50, mode)

    def test_invalid_floating_potential(self):
        for potential in (float("nan"), float("inf"), "bad", None, True):
            with self.subTest(floating_potential=potential), self.assertRaises(ValueError):
                generate_triangular_ramp(150, potential, 5)

    def test_dead_times_are_included_in_total_duration(self):
        dt, sequence = generate_triangular_ramp(150, 0, 5)
        words = [int(value, 16) for value in sequence.split(", ")]
        self.assertEqual(dt, 625)
        self.assertEqual(len(words), 240)
        self.assertEqual(dt * len(words), 150_000)
        self.assertEqual(words[:8], [0x81000000] * 8)
        self.assertEqual(words[116:124], [0x81000000] * 8)
        self.assertEqual(words[232:-1], [0x01000000] * 7)
        self.assertEqual(words[-1], 0)
        self.assertEqual((116 - 8 + 232 - 124) * dt, 135_000)

    def test_total_timing_and_hold_rounding(self):
        for total_ms, dead_ms in ((100, 10), (15, 1), (123.456, 1.234), (0.011, 0.001)):
            with self.subTest(total=total_ms, dead_time=dead_ms):
                dt, per_leg, hold_samples = _sampling_parameters(total_ms, dead_ms)
                result_dt, sequence = generate_triangular_ramp(total_ms, 0, dead_ms)
                words = sequence.split(", ")
                self.assertEqual(dt, result_dt)
                self.assertEqual(len(words), 4 * per_leg + 3 * hold_samples)
                self.assertLessEqual(abs(len(words) * dt - total_ms * 1000), dt)
                self.assertGreaterEqual(hold_samples * dt, dead_ms * 1000)
                self.assertLess(hold_samples * dt - dead_ms * 1000, dt)

    def test_rejects_dead_times_that_leave_no_room_for_triangle(self):
        for total_ms, dead_ms in ((150, 50), (150, 51), (0.008, 0.001), (0.010, 0.001)):
            with self.subTest(total=total_ms, dead_time=dead_ms), self.assertRaises(ValueError):
                generate_triangular_ramp(total_ms, 0, dead_ms)

    def test_final_sample_always_clears_all_register_bits(self):
        for duration_ms in (0.008, 150):
            for potential in (0, -20, 20):
                for dead_time_ms in ((0,) if duration_ms == 0.008 else (0, 0.001, 5)):
                    with self.subTest(duration=duration_ms, potential=potential, dead_time=dead_time_ms):
                        _, sequence = generate_triangular_ramp(duration_ms, potential, dead_time_ms)
                        words = [int(value, 16) for value in sequence.split(", ")]
                        self.assertEqual(words[-1], 0)
                        self.assertTrue(all((word >> 24) & 1 for word in words[:-1]))

    def test_invalid_dead_time(self):
        for dead_time_ms in (-1, float("nan"), float("inf"), "bad", None, True):
            with self.subTest(dead_time_ms=dead_time_ms), self.assertRaises(ValueError):
                generate_triangular_ramp(150, 0, dead_time_ms)

    def test_invalid_duration(self):
        for duration in (0, -1, 0.007, float("nan"), float("inf"), "bad", None, True):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                generate_triangular_ramp(duration, 60)

    def test_import_does_not_load_gui(self):
        result = subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys; from triangular_ramp import generate_triangular_ramp; "
             "generate_triangular_ramp(150, 0); "
             "assert 'tkinter' not in sys.modules; assert 'ramp' not in sys.modules"],
            cwd=Path(__file__).parent, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
