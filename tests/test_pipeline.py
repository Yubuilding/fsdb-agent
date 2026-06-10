import os
import unittest
import subprocess
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fsdb_agent.pipeline import _parse_contributor_output, fsdb_report, run_pipeline, verdi_topology
from fsdb_agent.remote import RemoteHost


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
        self.assertTrue((out / "onetrace_contributors.json").exists())
        self.assertIn("tb_top.u_dut.u_req_ack.data", (out / "signal_list.txt").read_text())
        self.assertIn("OneTrace Active/Inactive Contributors", (out / "report.md").read_text())

    def test_run_debug_cli_passes_extended_pipeline_args(self):
        out = Path("/private/tmp/fsdb_agent_cli_test_debug")
        proc = subprocess.run(
            [
                "python3",
                "run_debug.py",
                "--case",
                "examples/simple_req_ack/case_dir",
                "--out",
                str(out),
                "--top",
                "tb_top.u_dut",
                "--fail-signal",
                "tb_top.u_dut.u_req_ack.data",
                "--signal",
                "tb_top.u_dut.extra_signal",
                "--signal-group",
                "hsm1b_command",
            ],
            text=True,
            capture_output=True,
            check=False,
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("tb_top.u_dut.extra_signal", (out / "signal_list.txt").read_text())

    def test_remote_topology_uses_verdi_tcl_not_pynpi_python(self):
        with TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            out = Path(tmp) / "out"
            case.mkdir()
            out.mkdir()
            (case / "sim.log").write_text("Error: tb_top.u_dut.data at time 10 ns\n", encoding="utf-8")
            calls = {}

            def fake_ssh_exec(remote, body):
                calls["body"] = body
                return CompletedProcess(args=[], returncode=0, stdout="", stderr="")

            def fake_rsync_from(remote, remote_path, local):
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_text(
                    "# status=TRACED_npiSchTraceFanIn\n"
                    "tb_top.u_dut.data\n"
                    "tb_top.u_dut.driver_q\n",
                    encoding="utf-8",
                )

            with (
                patch("fsdb_agent.pipeline.ensure_remote_dir"),
                patch("fsdb_agent.pipeline._stage_case_if_needed"),
                patch("fsdb_agent.pipeline.remote_path_exists", return_value=True),
                patch("fsdb_agent.pipeline.rsync_file_to"),
                patch("fsdb_agent.pipeline.rsync_from", side_effect=fake_rsync_from),
                patch("fsdb_agent.pipeline.ssh_exec", side_effect=fake_ssh_exec),
            ):
                result = verdi_topology(
                    case,
                    out,
                    top="tb_top.u_dut",
                    fail_signal="tb_top.u_dut.data",
                    depth=3,
                    remote=RemoteHost(alias="yiandisk"),
                )

        self.assertEqual(result["status"], "OK_VERDI_KDB")
        self.assertIn("xvfb-run -a verdi -batch", calls["body"])
        self.assertIn("trace_topology.tcl", calls["body"])
        self.assertNotIn("python3", calls["body"])

    def test_remote_wave_dump_prefers_pynpi_waveform_before_fsdbreport(self):
        with TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            out = Path(tmp) / "out"
            case.mkdir()
            out.mkdir()
            signal_file = out / "signal_list.txt"
            signal_file.write_text("hbm2e_tb.ch_vif_0.DQ\n", encoding="utf-8")
            calls = []

            def fake_ssh_exec(remote, body):
                calls.append(body)
                return CompletedProcess(args=[], returncode=0, stdout='{"status": "OK"}', stderr="")

            def fake_rsync_from(remote, remote_path, local):
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_text(
                    '{\n'
                    '  "status": "OK",\n'
                    '  "signals": {"hbm2e_tb.ch_vif_0.DQ": [{"time": "100ps", "value": "1"}]},\n'
                    '  "meta": {"mode": "pynpi_waveform"}\n'
                    '}\n',
                    encoding="utf-8",
                )

            with (
                patch("fsdb_agent.pipeline.ensure_remote_dir"),
                patch("fsdb_agent.pipeline.rsync_file_to"),
                patch("fsdb_agent.pipeline.remote_path_exists", return_value=True),
                patch("fsdb_agent.pipeline.rsync_from", side_effect=fake_rsync_from),
                patch("fsdb_agent.pipeline.ssh_exec", side_effect=fake_ssh_exec),
            ):
                result = fsdb_report(
                    out,
                    signal_file,
                    {"begin": "0ps", "end": "200ps"},
                    execute=True,
                    remote=RemoteHost(alias="yiandisk"),
                    case_dir=case,
                    remote_fsdb="/remote/fail.fsdb",
                )

        self.assertEqual(result["status"], "OK_REMOTE_PYNPI")
        self.assertEqual(result["wave_backend"], "pynpi.waveform")
        self.assertIn("run_pynpi_wave_dump.py", calls[0])
        self.assertNotIn("./run_wave_dump.sh", "\n".join(calls))

    def test_extract_script_uses_verdi_2023_waveutils_syntax(self):
        out = Path("/private/tmp/fsdb_agent_test_debug")
        run_pipeline(
            case_dir=Path("examples/simple_req_ack/case_dir"),
            out_dir=out,
            top="tb_top.u_dut",
            fail_signal="tb_top.u_dut.u_req_ack.data",
            depth=3,
            pre_window="1000ns",
            post_window="100ns",
        )

        script = (out / "run_fsdb_extract.sh").read_text()
        self.assertIn('wave_signal="${signal//./\\/}"', script)
        self.assertIn('fsdbextract "$FSDB" -disable_exit_on_error -o "$OUT"', script)
        self.assertIn('"${signal_args[@]}"', script)
        self.assertNotIn("fsdbextract -i", script)
        self.assertNotIn('-f "$SIGNALS"', script)
        wave_script = (out / "run_wave_dump.sh").read_text()
        self.assertIn("--csv-index", wave_script)
        self.assertIn('fsdbreport "$FOCUS" -s "$slash_signal"', wave_script)
        pynpi_script = (out / "run_pynpi_wave_dump.py").read_text()
        self.assertIn("from pynpi import waveform", pynpi_script)
        self.assertIn("waveform.sig_value_between", pynpi_script)
        self.assertIn("waveform.time_scale_unit", pynpi_script)
        self.assertIn("schema_version", pynpi_script)

    def test_hbm_assertion_report_generates_actionable_report(self):
        with TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            out = Path(tmp) / "out"
            case.mkdir()
            (case / "sim.log").write_text(
                "[0] ASSERTION LOG STARTED\n"
                "[13013402] [hbm2e_tb.hsm1b_8ch_logic_die_inst.u_chAB_wrapper.ch0_core.cmd_tsv_monitor_inst] "
                "ERROR: [13013402] Channel 0, Bank 2: REFSB command do not pull up tsv_wlact_pc0\n"
                "[13101971] [hbm2e_tb.hsm1b_8ch_logic_die_inst.u_chCD_wrapper.ch0_core.cmd_tsv_monitor_inst] "
                "ERROR: [13101971] Channel 2, Bank 0: SRE command do not pull down tsv_wlact_pc1\n",
                encoding="utf-8",
            )

            result = run_pipeline(
                case_dir=case,
                out_dir=out,
                top="hbm2e_tb.hsm1b_8ch_logic_die_inst",
                fail_signal=None,
                depth=3,
                pre_window="1000ns",
                post_window="100ns",
            )

            report = Path(result["report"]).read_text()
            signal_list = (out / "signal_list.txt").read_text()

        self.assertIn("HBM Assertion 结论", report)
        self.assertIn("first HBM assertion is `REFSB`", report)
        self.assertIn("prioritize row-command-to-WLACT response latency", report)
        self.assertIn("no waveform-based suspects are ranked", report)
        self.assertIn("cmd_tsv_monitor_inst.tsv_wlact_pc0", signal_list)
        self.assertIn("hbm2e_tb.ch_vif_0.rcmd_str", signal_list)
        self.assertIn("cmd_tsv_monitor_inst.tREF_WLACT_CHK", signal_list)

    def test_hbm2e_report_first_mismatch_overrides_noisy_sim_log_primary(self):
        with TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            out = Path(tmp) / "out"
            report_dir = case / "out" / "report"
            report_dir.mkdir(parents=True)
            (case / "sim.log").write_text(
                'Error: "./rtl/foo.sv", 12: tb_top.u_dut.bad: at time 200 ps\n'
                "UVM_ERROR ./env/hbm2e_scoreboard.sv(310) @ 48358252: uvm_test_top.env.scb [TEST_FAIL]\n",
                encoding="utf-8",
            )
            (report_dir / "hbm2e_general_report_basic_wr_rd_test_17881.log").write_text(
                "\n".join(
                    [
                        "==================================================",
                        " HBM2E Verification Report",
                        "==================================================",
                        "Channel[2] @ 12428760",
                        "[ERROR] PC0 DQ mismatch! Actual: 0xZbZf, Expected: 0x8bef (z_mask=0xffff)",
                        "[ERROR] PC0 DBI mismatch! Actual: 0xf6, Expected: 0x0 (z_mask=0xff)",
                        "Channel[2] Total Errors: 2",
                        "Channel[2] DQ Errors: 1",
                        "Channel[2] DBI Errors: 1",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            run_pipeline(
                case_dir=case,
                out_dir=out,
                top="hbm2e_tb",
                fail_signal="hbm2e_tb.ch_vif_2.DQ",
                depth=3,
                pre_window="200ns",
                post_window="80ns",
            )

            fail_window = (out / "fail_window.json").read_text()
            signal_list = (out / "signal_list.txt").read_text()

        self.assertIn('"fail_time": "12428.76ns"', fail_window)
        self.assertIn("hbm2e_tb.ch_vif_2.dq_exp", signal_list)
        self.assertIn("hbm2e_tb.ch_vif_2.RDQS_t", signal_list)

    def test_parse_onetrace_contributors(self):
        parsed = _parse_contributor_output(
            "\n".join(
                [
                    "# status=TRACED_ACTIVE_CONTRIBUTORS",
                    "# tried=npiOneTraceActiveContributors,npiOneTraceInactiveContributors",
                    "ACTIVE\t/tb_top/u_dut/state\tactive contributor state raw",
                    "INACTIVE\ttb_top.u_dut.reset_n\tinactive contributor reset raw",
                    "CONTRIBUTOR\ttb_top.u_dut.sel\tgeneric contributor raw",
                    "",
                ]
            )
        )

        self.assertEqual(parsed["status"], "TRACED_ACTIVE_CONTRIBUTORS")
        self.assertEqual(parsed["meta"]["tried"], "npiOneTraceActiveContributors,npiOneTraceInactiveContributors")
        self.assertEqual(parsed["active_contributors"][0]["signal"], "tb_top.u_dut.state")
        self.assertEqual(parsed["inactive_contributors"][0]["signal"], "tb_top.u_dut.reset_n")
        self.assertEqual(parsed["generic_contributors"][0]["signal"], "tb_top.u_dut.sel")

    def test_parse_onetrace_skips_usage_text_false_positives(self):
        parsed = _parse_contributor_output(
            "\n".join(
                [
                    "# status=TRACED_GENERIC_CONTRIBUTORS",
                    "CONTRIBUTOR\tnpiNlCondTraceDriver.\tInvalid npiNlCondTraceDriver. Please refer to help below. Usage: npiNlCondTraceDriver -refHandle HANDLE",
                    "CONTRIBUTOR\tbelow.\tInvalid npiNlCondTraceDriver. Please refer to help below. Usage: npiNlCondTraceDriver -refHandle HANDLE",
                    "",
                ]
            )
        )

        self.assertEqual(parsed["generic_contributors"], [])


    def test_default_path_attempts_pynpi_without_explicit_remote_fsdb(self):
        """When remote_fsdb is not provided, fsdb_report should derive it and try PyNPI."""
        with TemporaryDirectory() as tmp:
            case = Path(tmp) / "my_case"
            out = Path(tmp) / "out"
            case.mkdir()
            out.mkdir()
            signal_file = out / "signal_list.txt"
            signal_file.write_text("tb_top.sig\n", encoding="utf-8")
            calls = []

            def fake_ssh_exec(remote, body):
                calls.append(body)
                return CompletedProcess(args=[], returncode=0, stdout="", stderr="")

            def fake_rsync_from(remote, remote_path, local):
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_text(
                    '{"status": "OK", "signals": {"tb_top.sig": []}}\n',
                    encoding="utf-8",
                )

            checked_paths = []

            def fake_remote_path_exists(remote, path):
                checked_paths.append(path)
                return True

            with (
                patch("fsdb_agent.pipeline.ensure_remote_dir"),
                patch("fsdb_agent.pipeline.rsync_file_to"),
                patch("fsdb_agent.pipeline.remote_path_exists", side_effect=fake_remote_path_exists),
                patch("fsdb_agent.pipeline.rsync_from", side_effect=fake_rsync_from),
                patch("fsdb_agent.pipeline.ssh_exec", side_effect=fake_ssh_exec),
            ):
                result = fsdb_report(
                    out,
                    signal_file,
                    {"begin": "0ps", "end": "200ps"},
                    execute=True,
                    remote=RemoteHost(alias="yiandisk"),
                    case_dir=case,
                    # NO remote_fsdb -- should derive from case_dir
                )

        # PyNPI should have been attempted with derived path
        self.assertEqual(result["status"], "OK_REMOTE_PYNPI")
        self.assertEqual(result["wave_backend"], "pynpi.waveform")
        # Derived path should contain the case name
        self.assertTrue(
            any("my_case" in p and "fail.fsdb" in p for p in checked_paths),
            f"Expected derived fail.fsdb path, checked: {checked_paths}",
        )
        # Should have backend_attempts with pynpi entry
        self.assertIn("backend_attempts", result)
        self.assertTrue(len(result["backend_attempts"]) > 0)
        pynpi_attempt = result["backend_attempts"][0]
        self.assertEqual(pynpi_attempt["backend"], "pynpi.waveform")
        self.assertEqual(pynpi_attempt["status"], "OK")

    def test_backend_attempts_and_pynpi_status_in_result(self):
        """Verify backend_attempts and pynpi_status are in final wave_data."""
        with TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            out = Path(tmp) / "out"
            case.mkdir()
            out.mkdir()
            signal_file = out / "signal_list.txt"
            signal_file.write_text("tb_top.sig\n", encoding="utf-8")

            def fake_ssh_exec(remote, body):
                return CompletedProcess(args=[], returncode=0, stdout="", stderr="")

            def fake_rsync_from(remote, remote_path, local):
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_text(
                    '{"status": "PARTIAL", "signals": {"tb_top.sig": [{"time": "0ps", "value": "1"}]}}\n',
                    encoding="utf-8",
                )

            with (
                patch("fsdb_agent.pipeline.ensure_remote_dir"),
                patch("fsdb_agent.pipeline.rsync_file_to"),
                patch("fsdb_agent.pipeline.remote_path_exists", return_value=True),
                patch("fsdb_agent.pipeline.rsync_from", side_effect=fake_rsync_from),
                patch("fsdb_agent.pipeline.ssh_exec", side_effect=fake_ssh_exec),
            ):
                result = fsdb_report(
                    out,
                    signal_file,
                    {"begin": "0ps", "end": "200ps"},
                    execute=True,
                    remote=RemoteHost(alias="yiandisk"),
                    case_dir=case,
                    remote_fsdb="/remote/fail.fsdb",
                )

        # Fine-grained status preserved
        self.assertEqual(result["status"], "OK_REMOTE_PYNPI")
        self.assertEqual(result["pynpi_status"], "PARTIAL")
        # backend_attempts propagated to result
        self.assertIn("backend_attempts", result)
        self.assertTrue(len(result["backend_attempts"]) >= 1)
        self.assertEqual(result["backend_attempts"][0]["backend"], "pynpi.waveform")
        self.assertEqual(result["backend_attempts"][0]["status"], "OK")
        self.assertIn("elapsed_ms", result["backend_attempts"][0])
        self.assertEqual(result["backend_attempts"][0]["returncode"], 0)

    def test_remote_pynpi_failure_backend_attempts_include_returncode(self):
        """PyNPI failures keep the remote exit code in backend_attempts."""
        for code in (124, 1):
            with self.subTest(returncode=code):
                with TemporaryDirectory() as tmp:
                    case = Path(tmp) / "case"
                    out = Path(tmp) / "out"
                    case.mkdir()
                    out.mkdir()
                    signal_file = out / "signal_list.txt"
                    signal_file.write_text("tb_top.sig\n", encoding="utf-8")

                    def fake_ssh_exec(remote, body):
                        return CompletedProcess(args=[], returncode=code, stdout="", stderr="")

                    with (
                        patch("fsdb_agent.pipeline.ensure_remote_dir"),
                        patch("fsdb_agent.pipeline.rsync_file_to"),
                        patch("fsdb_agent.pipeline.remote_path_exists", return_value=True),
                        patch("fsdb_agent.pipeline.rsync_from"),
                        patch("fsdb_agent.pipeline.ssh_exec", side_effect=fake_ssh_exec),
                    ):
                        result = fsdb_report(
                            out,
                            signal_file,
                            {"begin": "0ps", "end": "200ps"},
                            execute=True,
                            remote=RemoteHost(alias="yiandisk"),
                            case_dir=case,
                            remote_fsdb="/remote/fail.fsdb",
                        )

                pynpi_attempt = result["backend_attempts"][0]
                self.assertEqual(pynpi_attempt["backend"], "pynpi.waveform")
                self.assertEqual(pynpi_attempt["status"], "FAILED")
                self.assertEqual(pynpi_attempt["returncode"], code)
                self.assertIn("elapsed_ms", pynpi_attempt)


class PyNPIContractTest(unittest.TestCase):
    """Integration tests that require Verdi/pynpi on the remote host.

    Skipped unless PYNPI_CONTRACT_TEST=1 is set.
    """

    @unittest.skipUnless(
        os.environ.get("PYNPI_CONTRACT_TEST"),
        "requires remote Verdi host (set PYNPI_CONTRACT_TEST=1)",
    )
    def test_pynpi_waveform_api_contract(self):
        """Probe dir(pynpi.waveform) and verify expected functions exist."""
        import subprocess
        probe_script = (
            "export VERDI_HOME=/home/yian/Synopsys/verdi/V-2023.12-SP2 && "
            "export LD_LIBRARY_PATH=$VERDI_HOME/share/NPI/lib/linux64:$LD_LIBRARY_PATH && "
            "PYTHONPATH=$VERDI_HOME/share/NPI/python "
            "python3 -c "
            "'from pynpi import waveform; "
            "funcs=[f for f in dir(waveform) if not f.startswith(chr(95))]; "
            "need=[chr(111)+chr(112)+chr(101)+chr(110),chr(99)+chr(108)+chr(111)+chr(115)+chr(101)]; "
            "missing=[f for f in need if f not in funcs]; "
            "print(funcs); exit(1 if missing else 0)'"
        )
        proc = subprocess.run(
            ["ssh", "yiandisk", "bash", "-lc", probe_script],
            text=True, capture_output=True, timeout=30, check=False,
        )
        self.assertEqual(
            proc.returncode, 0,
            "PyNPI API contract probe failed: %s %s" % (proc.stdout, proc.stderr),
        )

    @unittest.skipUnless(
        os.environ.get("PYNPI_CONTRACT_TEST"),
        "requires remote Verdi host (set PYNPI_CONTRACT_TEST=1)",
    )
    def test_pynpi_init_succeeds(self):
        """Verify npisys.init works on the remote Verdi host."""
        import subprocess
        init_script = (
            "export VERDI_HOME=/home/yian/Synopsys/verdi/V-2023.12-SP2 && "
            "export LD_LIBRARY_PATH=$VERDI_HOME/share/NPI/lib/linux64 && "
            "PYTHONPATH=$VERDI_HOME/share/NPI/python "
            "python3 -c "
            "'from pynpi import npisys; npisys.init([chr(112)]); print(chr(79)+chr(75))'"
        )
        proc = subprocess.run(
            ["ssh", "yiandisk", "bash", "-lc", init_script],
            text=True, capture_output=True, timeout=30, check=False,
        )
        self.assertEqual(proc.returncode, 0, "PyNPI init failed: %s" % proc.stderr)
        self.assertIn("OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
