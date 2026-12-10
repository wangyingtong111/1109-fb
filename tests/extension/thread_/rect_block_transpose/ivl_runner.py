from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _find_oss_root() -> Path:
    env_root = os.environ.get("OSS_CAD_SUITE_ROOT")
    if env_root and (Path(env_root) / "lib" / "ivl" / "ivl.exe").exists():
        return Path(env_root)

    iverilog = shutil.which("iverilog")
    if iverilog:
        candidate = Path(iverilog).resolve().parent.parent
        if (candidate / "lib" / "ivl" / "ivl.exe").exists():
            return candidate

    candidates = [
        Path(r"F:\GSB\batches\lowlevel-formal-20261209\tools\cad\oss-cad-suite"),
        Path(r"E:\GSB\lowlevel-formal-20261209\tools\cad\oss-cad-suite"),
    ]
    for candidate in candidates:
        if (candidate / "lib" / "ivl" / "ivl.exe").exists():
            return candidate
    raise RuntimeError("Unable to locate the OSS CAD Suite Icarus installation")


OSS_ROOT = _find_oss_root()
IVL_DIR = OSS_ROOT / "lib" / "ivl"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = (
        str(OSS_ROOT / "bin")
        + os.pathsep
        + str(OSS_ROOT / "lib")
        + os.pathsep
        + env.get("PATH", "")
    )
    return env


def compile_verilog(source: Path, output: Path, top: str = "test") -> None:
    source = source.resolve()
    output = output.resolve()
    config = output.with_suffix(".ivl.conf")
    basedir = IVL_DIR.as_posix()
    config.write_text(
        "\n".join(
            [
                f"root:{top}",
                f"basedir:{basedir}",
                f"module:{(IVL_DIR / 'system.vpi').as_posix()}",
                f"module:{(IVL_DIR / 'vhdl_sys.vpi').as_posix()}",
                f"module:{(IVL_DIR / 'vhdl_textio.vpi').as_posix()}",
                f"module:{(IVL_DIR / 'v2005_math.vpi').as_posix()}",
                f"module:{(IVL_DIR / 'va_math.vpi').as_posix()}",
                f"module:{(IVL_DIR / 'v2009.vpi').as_posix()}",
                "generation:2012",
                "generation:no-specify",
                "generation:no-interconnect",
                "generation:assertions",
                "generation:xtypes",
                "generation:io-range-error",
                "generation:no-strict-ca-eval",
                "generation:no-strict-expr-width",
                "generation:shared-loop-index",
                "generation:no-allow-real-arg-to-bits",
                "generation:no-verilog-ams",
                "generation:strict-net-var-declaration",
                "generation:strict-parameter-declaration",
                "generation:icarus-misc",
                "warnings:nu",
                "ignore_missing_modules:false",
                f"out:{output}",
                "iwidth:32",
                "widthcap:65536",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    pp = subprocess.Popen(
        [str(IVL_DIR / "ivlpp.exe"), str(source)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_env(),
    )
    assert pp.stdout is not None
    cc = subprocess.run(
        [
            str(IVL_DIR / "ivl.exe"),
            "-C",
            str(config),
            "-C",
            str(IVL_DIR / "vvp.conf"),
            "-",
        ],
        stdin=pp.stdout,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_env(),
    )
    pp.stdout.close()
    pp_stderr = pp.stderr.read().decode("gbk", errors="replace") if pp.stderr else ""
    pp.wait()
    if pp.returncode != 0:
        raise RuntimeError(f"ivlpp failed ({pp.returncode}):\n{pp_stderr}")
    if cc.returncode != 0 or not output.exists():
        raise RuntimeError(
            "ivl failed "
            f"({cc.returncode}):\n"
            f"stdout={cc.stdout.decode('gbk', errors='replace')}\n"
            f"stderr={cc.stderr.decode('gbk', errors='replace')}"
        )


def run_vvp(binary: Path) -> str:
    sim = subprocess.run(
        [str(OSS_ROOT / "bin" / "vvp.exe"), "-M", "-", str(binary.resolve())],
        capture_output=True,
        env=_env(),
    )
    output = (sim.stdout + sim.stderr).decode("gbk", errors="replace")
    if sim.returncode != 0:
        raise RuntimeError(f"vvp failed ({sim.returncode}):\n{output}")
    return output


def run_veriloggen_iverilog(objs, display=False, top=None, outputfile=None,
                            include=None, define=None, libdir=None) -> str:
    import tempfile
    import veriloggen
    veriloggen_sim = veriloggen.simulation

    if not isinstance(objs, (tuple, list)):
        objs = [objs]
    if top is None:
        top = objs[0]
    top_name = getattr(top, "name", top)
    if outputfile is None:
        outputfile = "manual_veriloggen.out"

    code = veriloggen_sim._to_code(objs)
    fd, source_name = tempfile.mkstemp(prefix="manual_", suffix=".v", dir=Path.cwd())
    os.close(fd)
    source = Path(source_name)
    try:
        source.write_text(code, encoding="utf-8")
        binary = Path(outputfile).resolve()
        compile_verilog(source, binary, str(top_name))
        return run_vvp(binary)
    finally:
        try:
            source.unlink()
        except OSError:
            pass


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] == "compile":
        compile_verilog(Path(argv[2]), Path(argv[3]), argv[4] if len(argv) > 4 else "test")
        return 0
    if len(argv) >= 2 and argv[1] == "run":
        print(run_vvp(Path(argv[2])), end="")
        return 0
    print("usage: ivl_manual.py compile source.v output.vvp [top] | run output.vvp")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
