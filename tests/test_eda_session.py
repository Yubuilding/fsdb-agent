import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fsdb_agent.eda_session import (
    EdaCommandBlocked,
    EdaSessionConfig,
    LocalEdaSession,
    assert_safe_eda_command,
    run_command_batch,
    simv_ucli_argv,
)


PROMPT_SIM = (
    "import sys\n"
    "sys.stdout.write('ucli% ')\n"
    "sys.stdout.flush()\n"
    "for line in sys.stdin:\n"
    "    cmd = line.strip()\n"
    "    print('got:' + cmd)\n"
    "    sys.stdout.flush()\n"
    "    if cmd == 'quit':\n"
    "        break\n"
    "    sys.stdout.write('ucli% ')\n"
    "    sys.stdout.flush()\n"
)


class EdaSessionTest(unittest.TestCase):
    def test_local_session_sends_guarded_commands_and_records_log(self):
        with TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "session.log"
            session = LocalEdaSession(
                EdaSessionConfig(
                    argv=[sys.executable, "-u", "-c", PROMPT_SIM],
                    log_path=log_path,
                    timeout_s=2,
                )
            )
            try:
                start = session.start()
                result = session.send("help run")
            finally:
                session.close()

            self.assertEqual(start.status, "OK")
            self.assertEqual(result.status, "OK")
            self.assertIn("got:help run", result.output)
            self.assertIn("command: help run", log_path.read_text())

    def test_dangerous_ucli_command_is_blocked_by_default(self):
        with self.assertRaises(EdaCommandBlocked):
            assert_safe_eda_command("run -absolute 100ps")
        assert_safe_eda_command("run -absolute 100ps", allow_dangerous=True)

    def test_run_command_batch_returns_transcript(self):
        result = run_command_batch(
            EdaSessionConfig(argv=[sys.executable, "-u", "-c", PROMPT_SIM], timeout_s=2),
            ["scope tb_top", "get signal_a"],
        )

        commands = [item["command"] for item in result["transcript"]]
        self.assertIn("<start>", commands)
        self.assertIn("scope tb_top", commands)
        self.assertIn("get signal_a", commands)

    def test_simv_ucli_argv_uses_current_vcs_runtime_style(self):
        argv = simv_ucli_argv("out/obj/hbm2e_tb.simv", ["+TEST_SEED=1223"])
        self.assertEqual(argv, ["out/obj/hbm2e_tb.simv", "-no_save", "-ucli", "+TEST_SEED=1223"])


if __name__ == "__main__":
    unittest.main()
