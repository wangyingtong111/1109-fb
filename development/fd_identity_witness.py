#!/usr/bin/env python3
# This file is Copyright 2024 Volatility Foundation and licensed under the Volatility Software License 1.0
# which is available at https://www.volatilityfoundation.org/license/vsl-v1.0
#
"""Guest-side witness generator for open file identity cross-checks.

This script runs *inside* the Linux guest (not under volatility). It reproduces
the classic deleted-and-recreated log scenario with two processes:

* process A ("holder") opens a temporary log, hard links it from a second
  directory, deletes the original directory name, recreates a new log with the
  same name in place and duplicates one of its descriptors,
* process B ("peer") opens the old file through the second directory name.

Both processes record a witness (the descriptor and file information they can
see from user space, via /proc/self/fd and /proc/self/fdinfo) before and after
the re-open, then keep running so a memory sample can be taken (e.g. stopping
the QEMU guest and saving the RAM). The witness JSON can then be placed next
to the memory image as ``<image>.fdwitness.json`` so the volatility test suite
can cross-check the ``linux.lsof.Lsof --identity`` view against ground truth.

Usage:
    python3 fd_identity_witness.py [--output fdwitness.json] [--hold 3600]
"""

import argparse
import json
import os
import sys
import tempfile
import time

OLD_CONTENTS = b"old log contents\n"
NEW_CONTENTS = b"new log contents\n"
SEEK_OFFSET = 5


def set_comm(name):
    """Best-effort renaming of the process so it is easy to spot in lsof."""
    try:
        import ctypes

        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(15, name.encode("ascii")[:15], 0, 0, 0)  # PR_SET_NAME
    except Exception:
        pass


def witness_record(process, name, phase, fd):
    """Records everything this process knows about one of its descriptors."""
    stat = os.fstat(fd)
    position = None
    with open(f"/proc/self/fdinfo/{fd}") as fdinfo:
        for line in fdinfo:
            if line.startswith("pos:"):
                position = int(line.split()[1])
                break
    return {
        "process": process,
        "name": name,
        "phase": phase,
        "pid": os.getpid(),
        "fd": fd,
        "path": os.readlink(f"/proc/self/fd/{fd}"),
        "dev": f"{os.major(stat.st_dev)}:{os.minor(stat.st_dev)}",
        "ino": stat.st_ino,
        "pos": position,
    }


def hold(hold_time):
    """Keeps the process (and its descriptors) alive for the memory sample."""
    deadline = time.monotonic() + hold_time
    while time.monotonic() < deadline:
        time.sleep(1)


def run_peer(link_path, records_path, hold_time):
    """Process B: accesses the old file through a different directory name."""
    set_comm("fdwitnessB")
    fd = os.open(link_path, os.O_RDONLY)
    record = witness_record("B", "old_log_via_link", "after", fd)
    with open(records_path, "w") as output:
        json.dump([record], output, indent=2)
    hold(hold_time)
    os._exit(0)


def run_holder(workdir, output_path, hold_time):
    """Process A: deletes and recreates its log, then witnesses both opens."""
    set_comm("fdwitnessA")
    records = []

    link_dir = os.path.join(workdir, "archive")
    os.mkdir(link_dir)
    log_path = os.path.join(workdir, "access.log")
    link_path = os.path.join(link_dir, "access.log")

    fd_old = os.open(log_path, os.O_CREAT | os.O_RDWR, 0o600)
    os.write(fd_old, OLD_CONTENTS)
    # The old file stays reachable through a different directory name
    os.link(log_path, link_path)
    records.append(witness_record("A", "old_log", "before", fd_old))

    # The directory name is deleted and a new same-name log is created in place
    os.unlink(log_path)
    fd_new = os.open(log_path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    os.write(fd_new, NEW_CONTENTS)
    # A copy of the same open: shares the file offset with fd_new
    fd_dup = os.dup(fd_new)
    os.lseek(fd_new, SEEK_OFFSET, os.SEEK_SET)

    records.append(witness_record("A", "old_log", "after", fd_old))
    records.append(witness_record("A", "new_log", "after", fd_new))
    records.append(witness_record("A", "new_log_dup", "after", fd_dup))

    peer_records_path = output_path + ".peer"
    pid = os.fork()
    if pid == 0:
        run_peer(link_path, peer_records_path, hold_time)

    deadline = time.monotonic() + 30
    while not os.path.exists(peer_records_path):
        if time.monotonic() > deadline:
            raise RuntimeError("Peer process did not report its witness records")
        time.sleep(0.1)
    with open(peer_records_path) as peer_input:
        records.extend(json.load(peer_input))
    os.unlink(peer_records_path)

    with open(output_path, "w") as output:
        json.dump({"records": records}, output, indent=2)

    print(f"Witness records written to {output_path}", flush=True)
    print(
        f"Processes {os.getpid()} (A) and {pid} (B) are holding their "
        f"descriptors for {hold_time} seconds; take the memory sample now.",
        flush=True,
    )
    hold(hold_time)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default="fdwitness.json",
        help="Path of the witness JSON file to write (default: fdwitness.json)",
    )
    parser.add_argument(
        "--hold",
        type=int,
        default=3600,
        help="How long to keep the descriptors open, in seconds (default: 3600)",
    )
    args = parser.parse_args()

    workdir = tempfile.mkdtemp(prefix="fdwitness-")
    try:
        run_holder(workdir, args.output, args.hold)
    finally:
        try:
            os.unlink(os.path.join(workdir, "archive", "access.log"))
            os.unlink(os.path.join(workdir, "access.log"))
            os.rmdir(os.path.join(workdir, "archive"))
            os.rmdir(workdir)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
