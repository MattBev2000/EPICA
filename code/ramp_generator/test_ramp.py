"""Regression checks for interactive editing and waveform persistence."""

import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ramp


@contextmanager
def test_directory():
    # Normal inherited Windows permissions also work in restricted workspaces.
    path = Path(__file__).parent / f"test_output_{uuid.uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        for file in path.iterdir():
            file.unlink()
        path.rmdir()


class WaveformTests(unittest.TestCase):
    def setUp(self):
        self.steps = [ramp.step_from_table_values(row, i + 1)
                      for i, row in enumerate(ramp.DEFAULT_SEQUENCE)]

    def test_insert_splits_segment_and_uses_other_curves(self):
        before = ramp.build_ramp(self.steps, 0)
        edited, index = ramp.edit_plot_point(self.steps, 31, "pre", -123)
        self.assertEqual(len(edited), len(self.steps) + 1)
        self.assertEqual(sum(s.points for s in edited[1:index + 1]), 31)
        self.assertEqual(edited[index].pre, 123)
        self.assertEqual(edited[index].pol, 1)
        for field in ("pwm", "pwm4q"):
            self.assertEqual(getattr(edited[index], field), getattr(before[30], field))
        self.assertEqual(len(ramp.build_ramp(edited, 0)), len(before))
        self.assertEqual(edited[index + 1].note, "negative ramp")
        self.assertEqual(self.steps[2].points, 60)

    def test_boundaries_and_single_sample_splits(self):
        for position in range(len(ramp.build_ramp(self.steps, 0)) + 1):
            with self.subTest(position=position):
                edited, index = ramp.edit_plot_point(self.steps, position, "pwm", 99)
                self.assertEqual(sum(s.points for s in edited[1:index + 1]), position)
                self.assertEqual(edited[index].pwm, 99)
                self.assertEqual(sum(s.points for s in edited[1:]), 250)
                for step in edited:
                    ramp.step_from_table_values(tuple(getattr(step, f if f != "step" else "points")
                                                     for f in ramp.TABLE_FIELDS), 1)

    def test_digital_edit_and_existing_point(self):
        edited, index = ramp.edit_plot_point(self.steps, 61, "enable", 0)
        self.assertEqual(len(edited), len(self.steps))
        self.assertEqual(index, 2)
        self.assertEqual(edited[index].enable, 0)
        self.assertEqual(edited[index].pre, self.steps[index].pre)

    def test_csv_legacy_and_named_roundtrip(self):
        rows = [tuple(str(v) for v in row) for row in ramp.DEFAULT_SEQUENCE]
        name = 'Waveform, "prova" è\nseconda riga'
        with test_directory() as directory:
            path = str(Path(directory) / "ramp.csv")
            ramp.write_table_csv(path, rows)
            self.assertEqual(ramp.read_waveform_csv(path), (rows, ""))
            ramp.write_table_csv(path, rows, name)
            self.assertEqual(ramp.read_waveform_csv(path), (rows, name))
            self.assertEqual(ramp.read_table_csv(path), rows)
            Path(path).write_text("waveform_name,test\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ramp.read_waveform_csv(path)

    def test_register_generation_unchanged(self):
        samples = ramp.build_ramp(self.steps, 0)
        self.assertEqual(len(samples), 250)
        self.assertEqual(ramp.ramp_to_hex_string(samples[:2], 0), "0x81000000, 0x81000000")
        original = Path(__file__).with_name("epica_ramp.csv")
        imported = [ramp.step_from_table_values(row, i + 1)
                    for i, row in enumerate(ramp.read_table_csv(str(original)))]
        self.assertEqual(ramp.build_ramp(imported, 0), samples)


class EditorTests(unittest.TestCase):
    def setUp(self):
        def fail_on_error(title, message):
            self.fail(f"{title}: {message}")
        self.error_patch = patch.object(ramp.messagebox, "showerror", side_effect=fail_on_error)
        self.error_patch.start()
        self.addCleanup(self.error_patch.stop)
        self.app = ramp.RampGeneratorApp()
        self.app.update()
        self.app.refresh_plot()

    def tearDown(self):
        self.app.destroy()

    def test_right_click_then_table_edit(self):
        app = self.app
        field, left, right, top, bottom = app._plot_regions[0]
        count = len(app.table.get_children())
        app._on_plot_click(SimpleNamespace(x=left + (right - left) * 31 / 250,
                                          y=top + (bottom - top) / 4))
        self.assertEqual(len(app.table.get_children()), count + 1)
        selected = app.table.selection()[0]
        self.assertEqual(app.table.index(selected), 2)
        self.assertEqual(app._plot_steps[2].pre, 128)
        # Six synchronized markers (three analog panels and three digital lanes).
        self.assertEqual(len(app.plot_canvas.find_all()) > 6, True)
        ovals = [item for item in app.plot_canvas.find_all() if app.plot_canvas.type(item) == "oval"]
        self.assertEqual(len(ovals), (count + 1) * 6)
        selected_markers = [item for item in ovals if app.plot_canvas.itemcget(item, "fill") == "#ffbf00"]
        self.assertEqual(len(selected_markers), 6)
        xs = [(app.plot_canvas.coords(item)[0] + app.plot_canvas.coords(item)[2]) / 2
              for item in selected_markers]
        self.assertAlmostEqual(min(xs), max(xs))
        app._edit_widget = ramp.ttk.Entry(app.table)
        app._edit_widget.insert(0, "200")
        app._edit_cell = (selected, 3)
        app._finish_edit(selected, 3)
        app.refresh_plot()
        self.assertEqual(app._plot_steps[2].pre, 200)

    def test_exports_and_import_restore_name_without_closing(self):
        app = self.app
        with test_directory() as directory:
            path = str(Path(directory) / "wave.csv")
            app.waveform_name.set("Test waveform")
            with patch.object(ramp.filedialog, "asksaveasfilename", return_value=path):
                app.export_sequence()
            self.assertTrue(app.winfo_exists())
            app.waveform_name.set("changed")
            with patch.object(ramp.filedialog, "askopenfilename", return_value=path):
                app.import_table()
            self.assertEqual(app.waveform_name.get(), "Test waveform")
            with patch.object(ramp, "__file__", str(Path(directory) / "ramp.py")):
                app.export_string()
            text = (Path(directory) / "waveform_Test waveform.txt").read_text(encoding="utf-8")
            self.assertEqual(text, app.result[1])
            dialog = [child for child in app.winfo_children() if isinstance(child, ramp.tk.Toplevel)][0]
            copy_button = [child for child in dialog.winfo_children() if isinstance(child, ramp.ttk.Button)][0]
            copy_button.invoke()
            self.assertEqual(app.clipboard_get(), text)


if __name__ == "__main__":
    unittest.main()
