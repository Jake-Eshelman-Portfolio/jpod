"""Sandbox tests for dif-netlists.py. Run:  python -m unittest discover hardware/helper_scripts/tests"""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "dif-netlists.py"
FIX = HERE / "fixtures"


def run(before, after, *extra):
    return subprocess.run([sys.executable, str(SCRIPT), str(FIX / before), str(FIX / after), *extra],
                          capture_output=True, text=True)


def load_generate():
    spec = importlib.util.spec_from_file_location("generate_netlist", HERE.parent / "generate-netlist.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CompactFormat(unittest.TestCase):
    """The .xml fixtures stand in for raw kicad-cli output; .txt is the expected snapshot."""

    def test_xml_reduces_to_expected_snapshot(self):
        gen = load_generate()
        for name in ("baseline", "cosmetic", "broken"):
            with self.subTest(name=name):
                self.assertEqual(gen.compact(FIX / f"{name}.xml"),
                                 (FIX / f"{name}.txt").read_text(encoding="utf-8"))


class DiffNetlists(unittest.TestCase):
    def test_identical_passes(self):
        r = run("baseline.txt", "baseline.txt")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_cosmetic_change_passes(self):
        r = run("baseline.txt", "cosmetic.txt")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("net renamed: Net-(D1-A) -> Net-(R1-Pad2)", r.stdout)

    def test_cosmetic_rename_fails_when_strict(self):
        r = run("baseline.txt", "cosmetic.txt", "--strict-names")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_label_rename_fails(self):
        import tempfile
        text = (FIX / "baseline.txt").read_text(encoding="utf-8").replace("I2C_SDA", "SDA_RENAMED")
        with tempfile.TemporaryDirectory() as tmp:
            renamed = Path(tmp) / "renamed.txt"
            renamed.write_text(text, encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPT), str(FIX / "baseline.txt"), str(renamed)],
                               capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("net renamed: I2C_SDA -> SDA_RENAMED", r.stdout)

    def _variant(self, old, new):
        import tempfile
        text = (FIX / "baseline.txt").read_text(encoding="utf-8").replace(old, new)
        tmp = Path(tempfile.mkdtemp()) / "variant.txt"
        tmp.write_text(text, encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), str(FIX / "baseline.txt"), str(tmp)],
                              capture_output=True, text=True)

    def test_dnp_flag_change_fails(self):
        r = self._variant("R2\t4.7k\tResistor_SMD:R_0603\t-", "R2\t4.7k\tResistor_SMD:R_0603\tdnp")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("flags changed: R2", r.stdout)

    def test_old_snapshot_without_flags_still_compares(self):
        r = self._variant("\tResistor_SMD:R_0603\t-", "\tResistor_SMD:R_0603")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_broken_connection_fails(self):
        r = run("baseline.txt", "broken.txt")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("FAIL1  R2.2: I2C_SDA -> I2C_SCL", r.stdout)
        self.assertNotIn("U1.20", r.stdout)


if __name__ == "__main__":
    unittest.main()
