"""Replay a calibration firmware ELF under QEMU and capture its frame.

The runner only reads the UART bytes emitted inside a fixed observation
window - it never dumps or searches the guest address space. When the window
expires before a complete frame arrives, or the bytes are truncated, the
caller receives an explainable status instead of a guessed measurement.
"""
import subprocess


STATUS_OK = "OK"
STATUS_BAD_BOARD = "BAD_BOARD"
STATUS_WINDOW_EXPIRED = "WINDOW_EXPIRED"
STATUS_TRUNCATED_FRAME = "TRUNCATED_FRAME"
STATUS_QEMU_ERROR = "QEMU_ERROR"


def default_qemu_path():
    return r"F:\GSB\batches\lowlevel-formal-20261209\tools\qemu\qemu-system-arm.exe"


def replay(elf_path, board, machine="lm3s6965evb", qemu_path=None,
           timeout=8.0, max_frame_bytes=512):
    """Run one QEMU configuration and return a structured capture result."""
    qemu_path = qemu_path or default_qemu_path()
    args = [
        qemu_path,
        "-M", machine,
        "-nographic",
        "-semihosting-config", f"enable=on,arg={board}",
        "-kernel", elf_path,
    ]
    try:
        completed = subprocess.run(
            args,
            capture_output=True,
            timeout=timeout,
            input=b"",
        )
    except subprocess.TimeoutExpired as exc:
        partial = (exc.stdout or b"") if isinstance(exc.stdout, bytes) else b""
        return {
            "status": STATUS_WINDOW_EXPIRED,
            "machine": machine,
            "board": board,
            "raw": partial[:max_frame_bytes],
            "detail": "observation window closed before SYS_EXIT",
            "returncode": None,
        }
    except OSError as exc:
        return {
            "status": STATUS_QEMU_ERROR,
            "machine": machine,
            "board": board,
            "raw": b"",
            "detail": str(exc),
            "returncode": None,
        }

    raw = completed.stdout or b""
    if len(raw) > max_frame_bytes:
        raw = raw[:max_frame_bytes]

    result = {
        "machine": machine,
        "board": board,
        "raw": raw,
        "returncode": completed.returncode,
        "stderr": (completed.stderr or b"").decode("latin1"),
    }
    if b"CALFRAME v1" not in raw:
        result["status"] = STATUS_TRUNCATED_FRAME
        result["detail"] = "frame header never observed inside the window"
        return result
    if b"STATUS=OK" in raw:
        result["status"] = STATUS_OK
    elif b"STATUS=BAD_BOARD" in raw:
        result["status"] = STATUS_BAD_BOARD
    else:
        result["status"] = STATUS_TRUNCATED_FRAME
        result["detail"] = "frame started but no terminal status was received"
    return result
