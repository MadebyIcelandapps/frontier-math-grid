import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "pilot_verify", Path(__file__).resolve().parents[1] / "pilot" / "verify.py"
)
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)

class PilotVerification(unittest.TestCase):
    def test_empty_and_complete_order_five(self):
        for graph in ("D??", "D~{"):
            r={"schema":"fmgrid-direct-v1","n":5,"graph6":graph,"best_bad":1}
            self.assertEqual(verify.audit(r),(1,(0,)*5))
            r["best_bad"]=0
            with self.assertRaisesRegex(ValueError,"found 1"):
                verify.audit(r)

    def test_no_conflicts_on_nonmonochromatic_order_five(self):
        r={"schema":"fmgrid-direct-v1","n":5,"graph6":"D_?","best_bad":0}
        self.assertEqual(verify.audit(r)[0],0)

    def test_reject_nonzero_padding(self):
        r={"schema":"fmgrid-direct-v1","n":5,"graph6":"D?@","best_bad":0}
        with self.assertRaisesRegex(ValueError,"padding"):
            verify.audit(r)
