"""Run every firmware variant under QEMU and capture the UART transcript.

The QEMU ``loader`` device places the flat image at the RAM base and the
SiFive test finisher gives a clean process exit, so each run is deterministic
and needs no interactive handling.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys

QEMU = r"E:\GSB\lowlevel-formal-20261209\tools\qemu\qemu-system-riscv32.exe"
RAM_BASE = 0x80000000
VARIANTS = ["none", "entry1", "entry1_diag", "entry2",
            "entry2_diag", "both_diag"]


def run_one(root: pathlib.Path, variant: str, timeout: float = 10.0) -> dict:
    build = root / "build"
    runs = root / "runs"
    runs.mkdir(exist_ok=True)
    image = build / f"measure_{variant}.bin"
    out_path = runs / f"{variant}.out.txt"
    loader = f"loader,file={image},addr=0x{RAM_BASE:x},force-raw=on"
    cmd = [
        QEMU, "-machine", "virt", "-cpu", "rv32", "-nographic",
        "-bios", "none", "-device", loader,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out_path.write_text(proc.stdout)
    return {
        "variant": variant,
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "out_path": str(out_path),
    }


def main() -> int:
    root = pathlib.Path(__file__).resolve().parents[1]
    results = [run_one(root, variant) for variant in VARIANTS]
    for item in results:
        records = item["stdout"].count("EXC ")
        print(f"{item['variant']:12} exit={item['exit_code']} records={records}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
