"""Run public archival regressions via standard offline Python CI entry."""
from pathlib import Path
import subprocess
import unittest

class CaptureV2Tests(unittest.TestCase):
    def test_node_archival_regressions(self):
        result = subprocess.run(["node", "test_core111_capture.cjs"],
                                cwd=Path(__file__).resolve().parent,
                                capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn("MOON capture V2 acceptance: 8 scenarios PASS",result.stdout)
