import unittest
from pathlib import Path

from fsdb_agent.log_parser import parse_log


class LogParserTest(unittest.TestCase):
    def test_parse_uvm_error(self):
        data = parse_log(Path("examples/simple_req_ack/case_dir/sim.log"))
        self.assertEqual(data["event_count"], 2)
        self.assertEqual(data["primary_event"]["fail_time"], "125430ns")
        self.assertEqual(data["primary_event"]["severity"], "UVM_ERROR")
        self.assertEqual(data["primary_event"]["transaction_id"], "txn_1024")
        self.assertEqual(data["primary_event"]["candidate_signal"], "tb_top.u_dut.u_req_ack.data")


if __name__ == "__main__":
    unittest.main()
