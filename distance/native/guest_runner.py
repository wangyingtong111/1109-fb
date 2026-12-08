"""Deploy the workspace into the loopback guest and run the distance checks.

This mirrors what ``gsb-guest mfem`` does (tar the working tree, copy the
prebuilt serial bindings into ``mfem/`` without touching tracked code, and
run from a clean checkout) but drives SSH through :mod:`paramiko`, which is
available in the offline evaluation environment.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import tarfile
import time
from pathlib import Path

import paramiko


ROOT = Path(__file__).resolve().parents[2]
GUEST_DIR = Path(r"E:\GSB\lowlevel-formal-20261209\guest")
KEY = GUEST_DIR / "runner-ed25519"
HOST = "127.0.0.1"
PORT = 22861
USER = "runner"
LOCAL_TMP = Path(
    os.environ.get(
        "GUEST_LOCAL_TMP",
        r"E:\GSB\lowlevel-formal-20261209\service\codex-homes\C14\runs"
        r"\7b9923d834cd20c8c77c829c\tmp",
    )
)


def _git_files() -> list[str]:
    tracked = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    # The repository .gitignore excludes test subdirectories by default; force
    # inclusion of this package and its own test tree for the guest run.
    forced = subprocess.run(
        ["git", "ls-files", "--others", "-z", "--", "distance", "test/distance", "docs/distance"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    names = tracked.stdout.decode("utf-8").split("\0") + forced.stdout.decode("utf-8").split("\0")
    return list(dict.fromkeys(name for name in names if name))


def make_archive() -> Path:
    tmp = LOCAL_TMP / "mfem-guest-staging"
    tmp.mkdir(parents=True, exist_ok=True)
    archive = tmp / "workspace.tar.gz"
    if archive.exists():
        archive.unlink()
    with tarfile.open(archive, "w:gz", compresslevel=1, dereference=True) as tar:
        for name in _git_files():
            if name.endswith((".pyc", ".pyo")) or "__pycache__" in name:
                continue
            path = ROOT / name
            if path.is_file():
                tar.add(path, arcname=name, recursive=False)
    return archive


def connect() -> paramiko.SSHClient:
    key = paramiko.Ed25519Key.from_private_key_file(str(KEY))
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, port=PORT, username=USER, pkey=key, timeout=15,
                   banner_timeout=40, auth_timeout=30)
    return client


def run(client: paramiko.SSHClient, command: str, timeout: int = 900) -> tuple[int, str]:
    stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    code = stdout.channel.recv_exit_status()
    return code, out + ("\n[stderr]\n" + err if err else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "target",
        nargs="?",
        default="pytest",
        choices=("pytest", "study", "asan", "smoke", "quick"),
    )
    parser.add_argument("--markers", default="not native")
    args = parser.parse_args()

    archive = make_archive()
    remote = f"/tmp/distance-{int(time.time())}.tar.gz"
    client = connect()
    sftp = client.open_sftp()
    sftp.put(str(archive), remote)
    sftp.close()

    setup = f"""
set -e
export DEPLOY=/tmp/distance-run
rm -rf $DEPLOY
mkdir -p $DEPLOY
tar -xzf {remote} -C $DEPLOY
cd $DEPLOY
# Supply prebuilt bindings without replacing any tracked source file.
for f in $(find $HOME/gsb-wheels/mfem -type f); do
  rel=${{f#$HOME/gsb-wheels/mfem/}}
  target=$DEPLOY/mfem/$rel
  if [ ! -f "$target" ]; then mkdir -p "$(dirname "$target")"; cp "$f" "$target"; fi
done
export PYTHONPATH=$DEPLOY:$HOME/gsb-wheels
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
"""
    if args.target == "pytest":
        command = setup + f"\npython3 -m pytest test/distance -m '{args.markers}' -q -p no:cacheprovider\n"
    elif args.target == "study":
        command = setup + "\npython3 -m distance.run_study --resolutions 32 64 --orders 1 2\n"
    elif args.target == "asan":
        command = setup + "\npython3 -m distance.native.run_asan\n"
    else:
        if args.target == "quick":
            command = setup + "\npython3 test/distance/quick_mfem_check.py\n"
        else:
            command = setup + (
            "\npython3 -c \""
            "from distance.geometry import make_geometry;"
            "from distance.mfem_wrapper import DistanceSolver;"
            "s=DistanceSolver();r=s.solve(make_geometry('l-shape',24));"
            "print(r.summary());s.release()\"\n"
        )
    code, output = run(client, command)
    print(output)
    run(client, f"rm -rf {remote} /tmp/distance-run || true")
    client.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
