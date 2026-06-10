import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fsdb_agent.log_parser import parse_log


class LogParserTest(unittest.TestCase):
    def test_parse_uvm_error(self):
        data = parse_log(Path("examples/simple_req_ack/case_dir/sim.log"))
        self.assertEqual(data["event_count"], 2)
        self.assertEqual(data["primary_event"]["fail_time"], "125430ns")
        self.assertEqual(data["primary_event"]["severity"], "UVM_ERROR")
        self.assertEqual(data["primary_event"]["transaction_id"], "txn_1024")
        self.assertEqual(data["primary_event"]["candidate_signal"], "tb_top.u_dut.u_req_ack.data")

    def test_parse_hbm_assert_report_error(self):
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "sim.log"
            log.write_text(
                "[0] ASSERTION LOG STARTED\n"
                "[13013402] [hbm2e_tb.hsm1b_8ch_logic_die_inst.u_chAB_wrapper.ch0_core.cmd_tsv_monitor_inst] "
                "ERROR: [13013402] Channel 0, Bank 2: REFSB command do not pull up tsv_wlact_pc0\n",
                encoding="utf-8",
            )

            data = parse_log(log)

        self.assertEqual(data["event_count"], 1)
        self.assertEqual(data["primary_event"]["fail_time"], "13013402ps")
        self.assertEqual(data["primary_event"]["severity"], "ERROR")
        self.assertEqual(
            data["primary_event"]["candidate_signal"],
            "hbm2e_tb.hsm1b_8ch_logic_die_inst.u_chAB_wrapper.ch0_core.cmd_tsv_monitor_inst.tsv_wlact_pc0",
        )
        self.assertEqual(data["primary_event"]["component"], "hbm2e_tb.hsm1b_8ch_logic_die_inst.u_chAB_wrapper.ch0_core.cmd_tsv_monitor_inst")
        self.assertEqual(data["primary_event"]["metadata"]["format"], "hbm_assert_report")
        self.assertEqual(data["primary_event"]["metadata"]["channel"], 0)
        self.assertEqual(data["primary_event"]["metadata"]["bank"], 2)
        self.assertEqual(data["primary_event"]["metadata"]["command"], "REFSB")
        self.assertEqual(data["primary_event"]["metadata"]["signal"], "tsv_wlact_pc0")


if __name__ == "__main__":
    unittest.main()
