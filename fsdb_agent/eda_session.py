from __future__ import annotations

import argparse
import json
import os
import pty
import select
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path


DEFAULT_PROMPTS = ("ucli%", "UCLI%", "simv>", "verdi>")
DANGEROUS_COMMANDS = {
    "change",
    "deposit",
    "dumpfile",
    "force",
    "fsdbdumpfile",
    "fsdbdumpoff",
    "fsdbdumpon",
    "fsdbdumpvars",
    "restart",
    "run",
    "vcdplusfile",
}


class EdaSessionError(RuntimeError):
    pass


class EdaCommandBlocked(EdaSessionError):
    pass


@dataclass
class EdaCommandResult:
    command: str
    status: str
    output: str
    elapsed_s: float
    returncode: int | None = None

    def to_dict(self) -> dict:
        return {
            "command": self.command,
            "status": self.status,
            "output": self.output,
            "elapsed_s": round(self.elapsed_s, 3),
            "returncode": self.returncode,
        }


@dataclass
class EdaSessionConfig:
    argv: list[str]
    cwd: Path | None = None
    log_path: Path | None = None
    prompts: tuple[str, ...] = DEFAULT_PROMPTS
    timeout_s: float = 30.0
    allow_dangerous: bool = False


@dataclass
class LocalEdaSession:
    config: EdaSessionConfig
    process: subprocess.Popen | None = None
    _master_fd: int | None = None
    transcript: list[EdaCommandResult] = field(default_factory=list)

    def start(self) -> EdaCommandResult:
        if self.process is not None:
            raise EdaSessionError("EDA session is already started")
        if not self.config.argv:
            raise EdaSessionError("EDA session argv must not be empty")

        master_fd, slave_fd = pty.openpty()
        try:
            self.process = subprocess.Popen(
                self.config.argv,
                cwd=str(self.config.cwd) if self.config.cwd else None,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
            )
        finally:
            os.close(slave_fd)
        self._master_fd = master_fd
        result = self._read_until_prompt("<start>", self.config.timeout_s)
        self.transcript.append(result)
        self._append_log(result)
        return result

    def send(
        self,
        command: str,
        *,
        timeout_s: float | None = None,
        allow_dangerous: bool | None = None,
    ) -> EdaCommandResult:
        if self.process is None or self._master_fd is None:
            raise EdaSessionError("EDA session is not started")
        allow = self.config.allow_dangerous if allow_dangerous is None else allow_dangerous
        assert_safe_eda_command(command, allow_dangerous=allow)

        os.write(self._master_fd, (command.rstrip("\n") + "\n").encode())
        result = self._read_until_prompt(command, timeout_s or self.config.timeout_s)
        self.transcript.append(result)
        self._append_log(result)
        return result

    def close(self, close_command: str = "quit", timeout_s: float = 5.0) -> EdaCommandResult | None:
        if self.process is None:
            return None
        result = None
        if self.process.poll() is None and close_command:
            try:
                result = self.send(close_command, timeout_s=timeout_s, allow_dangerous=True)
            except (EdaSessionError, OSError):
                result = None
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=timeout_s)
        if self._master_fd is not None:
            try:
                os.close(self._master_fd)
            except OSError:
                pass
        self._master_fd = None
        return result

    def to_dict(self) -> dict:
        return {
            "argv": self.config.argv,
            "cwd": str(self.config.cwd) if self.config.cwd else None,
            "log_path": str(self.config.log_path) if self.config.log_path else None,
            "prompts": list(self.config.prompts),
            "allow_dangerous": self.config.allow_dangerous,
            "transcript": [item.to_dict() for item in self.transcript],
        }

    def _read_until_prompt(self, command: str, timeout_s: float) -> EdaCommandResult:
        if self.process is None or self._master_fd is None:
            raise EdaSessionError("EDA session is not started")

        started = time.monotonic()
        chunks: list[str] = []
        status = "TIMEOUT"
        while time.monotonic() - started < timeout_s:
            ready, _, _ = select.select([self._master_fd], [], [], 0.05)
            if ready:
                try:
                    data = os.read(self._master_fd, 4096)
                except OSError:
                    break
                if not data:
                    break
                text = data.decode(errors="replace")
                chunks.append(text)
                tail = "".join(chunks)[-2048:]
                if any(prompt in tail for prompt in self.config.prompts):
                    status = "OK"
                    break
            elif self.process.poll() is not None:
                status = "EXITED"
                break

        output = "".join(chunks)
        return EdaCommandResult(
            command=command,
            status=status,
            output=output,
            elapsed_s=time.monotonic() - started,
            returncode=self.process.poll(),
        )

    def _append_log(self, result: EdaCommandResult) -> None:
        if self.config.log_path is None:
            return
        self.config.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.config.log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"\n### command: {result.command}\n")
            fh.write(f"status: {result.status}, elapsed_s: {result.elapsed_s:.3f}\n")
            fh.write(result.output)
            if result.output and not result.output.endswith("\n"):
                fh.write("\n")


def assert_safe_eda_command(command: str, *, allow_dangerous: bool = False) -> None:
    if allow_dangerous:
        return
    normalized = command.strip()
    if not normalized or normalized.startswith("#"):
        return
    first = normalized.split(None, 1)[0].strip().lower().strip("{};")
    if first in DANGEROUS_COMMANDS:
        raise EdaCommandBlocked(
            f"Blocked EDA command `{first}`. Re-run with allow_dangerous=True only in an isolated output directory."
        )


def simv_ucli_argv(simv: str | Path, extra_args: list[str] | None = None, *, no_save: bool = True) -> list[str]:
    argv = [str(simv)]
    if no_save:
        argv.append("-no_save")
    argv.append("-ucli")
    if extra_args:
        argv.extend(extra_args)
    return argv


def run_command_batch(config: EdaSessionConfig, commands: list[str]) -> dict:
    session = LocalEdaSession(config)
    try:
        session.start()
        for command in commands:
            session.send(command)
    finally:
        session.close()
    return session.to_dict()


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a guarded interactive EDA session with fsdb-agent's native controller.")
    parser.add_argument("--cwd", type=Path, default=None, help="Working directory for the EDA process.")
    parser.add_argument("--log", type=Path, default=None, help="Transcript log path.")
    parser.add_argument("--timeout", type=float, default=30.0, help="Prompt wait timeout in seconds.")
    parser.add_argument("--prompt", action="append", default=[], help="Prompt marker to wait for. May repeat.")
    parser.add_argument("--cmd", action="append", default=[], help="Command to send after startup. May repeat.")
    parser.add_argument(
        "--allow-dangerous",
        action="store_true",
        help="Allow commands such as run/restart/force/dumpfile. Use only in isolated output directories.",
    )
    parser.add_argument("eda_argv", nargs=argparse.REMAINDER, help="EDA executable and arguments after --.")
    args = parser.parse_args(argv)
    if args.eda_argv and args.eda_argv[0] == "--":
        args.eda_argv = args.eda_argv[1:]
    if not args.eda_argv:
        parser.error("EDA executable is required after --")
    return args


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    config = EdaSessionConfig(
        argv=args.eda_argv,
        cwd=args.cwd,
        log_path=args.log,
        prompts=tuple(args.prompt) if args.prompt else DEFAULT_PROMPTS,
        timeout_s=args.timeout,
        allow_dangerous=args.allow_dangerous,
    )
    try:
        result = run_command_batch(config, args.cmd)
    except EdaCommandBlocked as exc:
        print(json.dumps({"status": "BLOCKED", "error": str(exc)}, indent=2), file=sys.stderr)
        raise SystemExit(2) from exc
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
