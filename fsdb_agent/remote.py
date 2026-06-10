"""SSH/rsync helpers for running EDA tools on a remote VCS/Verdi host.

The pipeline uses these helpers when --remote HOST is supplied with --execute-tools.
HOST must be an SSH alias that resolves without password prompts and points at a
machine with VCS/Verdi 2023 installed.
"""
from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path


class RemoteError(RuntimeError):
    pass


@dataclass
class RemoteHost:
    alias: str
    workdir: str = "/home/yian/HBM/working/fsdb_agent_work"
    env_prelude: str = (
        "export VCS_HOME=/home/yian/Synopsys/vcs/V-2023.12-SP2; "
        "export VERDI_HOME=/home/yian/Synopsys/verdi/V-2023.12-SP2; "
        "export PATH=$PATH:$VCS_HOME/bin:$VERDI_HOME/bin"
    )


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, check=False)


def ensure_remote_dir(host: RemoteHost, path: str) -> None:
    proc = _run(["ssh", host.alias, "mkdir", "-p", path])
    if proc.returncode != 0:
        raise RemoteError(f"mkdir -p {path} on {host.alias} failed: {proc.stderr.strip()}")


def rsync_to(host: RemoteHost, local: Path, remote_dir: str) -> None:
    src = str(local).rstrip("/") + ("/" if local.is_dir() else "")
    dst = f"{host.alias}:{remote_dir}"
    proc = _run(["rsync", "-a", "--delete", src, dst])
    if proc.returncode != 0:
        raise RemoteError(f"rsync to {dst} failed: {proc.stderr.strip()}")


def rsync_file_to(host: RemoteHost, local: Path, remote_path: str) -> None:
    proc = _run(["rsync", "-a", str(local), f"{host.alias}:{remote_path}"])
    if proc.returncode != 0:
        raise RemoteError(f"rsync file to {remote_path} failed: {proc.stderr.strip()}")


def rsync_from(host: RemoteHost, remote_path: str, local: Path) -> None:
    local.parent.mkdir(parents=True, exist_ok=True)
    proc = _run(["rsync", "-a", f"{host.alias}:{remote_path}", str(local)])
    if proc.returncode != 0:
        raise RemoteError(f"rsync from {remote_path} failed: {proc.stderr.strip()}")


def ssh_exec(host: RemoteHost, body: str) -> subprocess.CompletedProcess:
    """Run a shell snippet on host with EDA env loaded. Returns CompletedProcess."""
    script = f"set -euo pipefail\n{host.env_prelude}\n{body}"
    return _run(["ssh", host.alias, "bash", "-lc", shlex.quote(script)])


def remote_path_exists(host: RemoteHost, path: str) -> bool:
    proc = _run(["ssh", host.alias, "test", "-e", path])
    return proc.returncode == 0
