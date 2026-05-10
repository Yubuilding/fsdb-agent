import unittest
from pathlib import Path

from fsdb_agent.pipeline import run_pipeline


class PipelineTest(unittest.TestCase):
    def test_run_pipeline(self):
        out = Path("/private/tmp/fsdb_agent_test_debug")
        result = run_pipeline(
            case_dir=Path("examples/simple_req_ack/case_dir"),
            out_dir=out,
            top="tb_top.u_dut",
            fail_signal="tb_top.u_dut.u_req_ack.data",
            depth=3,
            pre_window="1000ns",
            post_window="100ns",
        )
        self.assertTrue(Path(result["report"]).exists())
        self.assertTrue((out / "case_summary.json").exists())
        self.assertTrue((out / "fail_window.json").exists())
        self.assertTrue((out / "open_case.tcl").exists())
        self.assertIn("tb_top.u_dut.u_req_ack.data", (out / "signal_list.txt").read_text())


if __name__ == "__main__":
    unittest.main()
