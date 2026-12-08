import contextlib
import csv
import io
import json
import tempfile
import os
import re

import pytest

from test import test_volatility, LinuxSamples


class TestLinuxVolshell:
    def test_linux_volshell(self, image, volatility, python):
        out = test_volatility.basic_volshell_test(
            image, volatility, python, volshellargs=("-l",)
        )
        assert out.count(b"<task_struct") > 100


class TestLinuxPslist:
    def test_linux_generic_pslist(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.pslist.PsList", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert (out.find(b"init") != -1) or (out.find(b"systemd") != -1)
        assert out.find(b"watchdog") != -1
        assert out.count(b"\n") > 10


class TestLinuxCheckIdt:
    def test_linux_generic_check_idt(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.check_idt.Check_idt", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert out.count(b"__kernel__") >= 10
        assert out.count(b"\n") > 10


class TestLinuxCheckSyscall:
    def test_linux_generic_check_syscall(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.check_syscall.Check_syscall", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert out.find(b"sys_close") != -1
        assert out.find(b"sys_open") != -1
        assert out.count(b"\n") > 100


class TestLinuxLsmod:
    def test_linux_generic_lsmod(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.lsmod.Lsmod", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert out.count(b"\n") > 10


class TestLinuxLsof:
    def test_linux_generic_lsof(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.lsof.Lsof", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert out.count(b"socket:") >= 10
        assert out.count(b"\n") > 35


class TestLinuxLsofIdentity:
    def _run_lsof_identity_csv(self, image, volatility, python, pluginargs=()):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.lsof.Lsof",
            image,
            volatility,
            python,
            pluginargs=("--identity",) + tuple(pluginargs),
            globalargs=("-r", "csv"),
        )
        assert rc == 0
        rows = list(csv.DictReader(io.StringIO(out.decode("utf-8"))))
        assert rows
        return rows

    def test_linux_generic_lsof_identity(self, image, volatility, python):
        rows = self._run_lsof_identity_csv(image, volatility, python)
        for row in rows:
            # The identity of a descriptor never depends on resolving paths
            assert row["FileAddr"].startswith("0x")
            assert row["InodeAddr"].startswith("0x") or row["InodeAddr"] == "-"

    def test_linux_generic_lsof_identity_shared_offset(self, image, volatility, python):
        # Descriptors that are copies of the same open share the same file
        # object, so within a single memory sample they must report the same
        # file offset
        rows = self._run_lsof_identity_csv(image, volatility, python)
        offsets_by_file = {}
        for row in rows:
            if row["FileAddr"] == "-" or row["Offset"] == "-":
                continue
            offsets_by_file.setdefault(row["FileAddr"], set()).add(row["Offset"])
        assert offsets_by_file
        for file_address, offsets in offsets_by_file.items():
            message = f"{file_address} has conflicting offsets: {offsets}"
            assert len(offsets) == 1, message

    def test_linux_generic_lsof_fd_filter(self, image, volatility, python):
        # Only the requested descriptors of the requested process are listed
        rows = self._run_lsof_identity_csv(
            image, volatility, python, pluginargs=("--pid", "1", "--fd", "0", "1", "2")
        )
        assert {int(row["PID"]) for row in rows} == {1}
        assert {int(row["FD"]) for row in rows} <= {0, 1, 2}

    def test_linux_specific_lsof_identity_witness(self, image, volatility, python):
        # Cross-check the identity view against the witness records left by the
        # test processes in the guest (development/fd_identity_witness.py)
        witness_path = image + ".fdwitness.json"
        if not os.path.exists(witness_path):
            pytest.skip("No fdwitness records for this image")

        with open(witness_path) as witness_file:
            witness = json.load(witness_file)
        records = [r for r in witness["records"] if r["phase"] == "after"]
        assert records

        rows = self._run_lsof_identity_csv(image, volatility, python)
        rows_by_pid_fd = {}
        for row in rows:
            rows_by_pid_fd[(int(row["PID"]), int(row["FD"]))] = row

        rows_by_name = {}
        for record in records:
            row = rows_by_pid_fd.get((record["pid"], record["fd"]))
            assert row is not None, f"Descriptor not found for {record}"
            assert int(row["Inode"]) == record["ino"]
            assert int(row["Offset"]) == record["pos"]
            assert row["Device"] == record["dev"]
            rows_by_name[record["name"]] = row

        # The deleted old log and the same-name replacement are different
        # files, even though their path strings are identical
        assert rows_by_name["old_log"]["Inode"] != rows_by_name["new_log"]["Inode"]
        # The peer opened the old file separately: same inode, different open
        # file description
        old_log = rows_by_name["old_log"]
        peer_old_log = rows_by_name["old_log_via_link"]
        assert old_log["Inode"] == peer_old_log["Inode"]
        assert old_log["InodeAddr"] == peer_old_log["InodeAddr"]
        assert old_log["FileAddr"] != peer_old_log["FileAddr"]
        # The duplicated descriptor is a copy of the same open: same file
        # object and same shared offset
        new_log = rows_by_name["new_log"]
        new_log_dup = rows_by_name["new_log_dup"]
        assert new_log["FileAddr"] == new_log_dup["FileAddr"]
        assert new_log["Offset"] == new_log_dup["Offset"]


class TestLinuxProcMaps:
    def test_linux_generic_proc_maps(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.proc.Maps", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert out.count(b"anonymous mapping") >= 10
        assert out.count(b"\n") > 100


class TestLinuxTtyCheck:
    def test_linux_generic_tty_check(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.tty_check.Tty_Check", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert out.find(b"__kernel__") != -1
        assert out.count(b"\n") >= 5


class TestLinuxSockstat:
    def test_linux_generic_sockstat(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.sockstat.Sockstat", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"AF_UNIX") >= 354
        assert out.count(b"AF_BLUETOOTH") >= 5
        assert out.count(b"AF_INET") >= 32
        assert out.count(b"AF_INET6") >= 20
        assert out.count(b"AF_PACKET") >= 1
        assert out.count(b"AF_NETLINK") >= 43


class TestLinuxLibraryList:
    def test_linux_specific_library_list(self, volatility, python):
        image = LinuxSamples.LINUX_GENERIC.value.path
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.library_list.LibraryList",
            image,
            volatility,
            python,
            pluginargs=("--pids", "2363"),
        )

        assert rc == 0
        assert re.search(
            rb"NetworkManager\s2363\s0x7f52cdda0000\s/lib/x86_64-linux-gnu/libnss_files.so.2",
            out,
        )

        assert out.count(b"\n") > 10


class TestLinuxPstree:
    def test_linux_generic_pstree(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.pstree.PsTree", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert (out.find(b"init") != -1) or (out.find(b"systemd") != -1)
        assert out.count(b"\n") > 10


class TestLinuxPidhashtable:
    def test_linux_generic_pidhashtable(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.pidhashtable.PIDHashTable", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert (out.find(b"init") != -1) or (out.find(b"systemd") != -1)
        assert out.count(b"\n") > 10


class TestLinuxBash:
    def test_linux_bash(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.bash.Bash", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"\n") > 10


class TestLinuxBoottime:
    def test_linux_generic_boottime(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.boottime.Boottime", image, volatility, python
        )

        assert rc == 0
        out = out.lower()
        assert out.count(b"utc") >= 1


class TestLinuxCapabilities:
    def test_linux_generic_capabilities(self, image, volatility, python):
        rc, out, err = test_volatility.runvol_plugin(
            "linux.capabilities.Capabilities",
            image,
            volatility,
            python,
            globalargs=("-vvv",),
        )

        if rc != 0 and err.count(b"Unsupported kernel capabilities implementation") > 0:
            # The linux-sample-1.bin kernel implementation isn't supported.
            # However, we can still check that the plugin requirements are met.
            return None

        assert rc == 0
        assert out.count(b"\n") > 10


class TestLinuxCheckCreds:
    def test_linux_generic_check_creds(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.check_creds.Check_creds", image, volatility, python
        )

        # linux-sample-1.bin has no processes sharing credentials.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxElfs:
    def test_linux_generic_elfs(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.elfs.Elfs", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"\n") > 10


class TestLinuxEnvars:
    def test_linux_generic_envars(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.envars.Envars", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"\n") > 10


class TestLinuxKthreads:
    def test_linux_generic_kthreads(self, image, volatility, python):
        rc, out, err = test_volatility.runvol_plugin(
            "linux.kthreads.Kthreads",
            image,
            volatility,
            python,
            globalargs=("-vvv",),
        )

        if rc != 0 and err.count(b"Unsupported kthread implementation") > 0:
            # The linux-sample-1.bin kernel implementation isn't supported.
            # However, we can still check that the plugin requirements are met.
            return None

        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxMalfind:
    def test_linux_generic_malfind(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.malfind.Malfind", image, volatility, python
        )

        # linux-sample-1.bin has no process memory ranges with potential injected code.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxMountinfo:
    def test_linux_generic_mountinfo(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.mountinfo.MountInfo", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"\n") > 10


class TestLinuxPsaux:
    def test_linux_generic_psaux(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.psaux.PsAux", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"\n") > 50


class TestLinuxPtrace:
    def test_linux_generic_ptrace(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.ptrace.Ptrace", image, volatility, python
        )

        # linux-sample-1.bin has no processes being ptraced.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxVmaregexscan:
    def test_linux_generic_vmaregexscan(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.vmaregexscan.VmaRegExScan",
            image,
            volatility,
            python,
            pluginargs=("--pid", "1", "--pattern", "\\x7fELF"),
        )

        assert rc == 0
        assert out.count(b"\n") > 10


class TestLinuxVmayarascanYaraRule:
    def test_linux_specific_vmayarascan_yara_rule(self, volatility, python):
        image = LinuxSamples.LINUX_GENERIC.value.path
        yara_rule_01 = r"""
            rule fullvmayarascan
            {
                strings:
                    $s1 = "_nss_files_parse_grent"
                    $s2 = "/lib64/ld-linux-x86-64.so.2"
                    $s3 = "(bufferend - (char *) 0) % sizeof (char *) == 0"
                condition:
                    all of them
            }
        """

        # FIXME: When the minimum Python version includes 3.12, replace the following with:
        # with tempfile.NamedTemporaryFile(delete_on_close=False) as fd: ...
        fd, filename = tempfile.mkstemp(suffix=".yar")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(yara_rule_01)

            rc, out, _err = test_volatility.runvol_plugin(
                "linux.vmayarascan.VmaYaraScan",
                image,
                volatility,
                python,
                pluginargs=("--pid", "8600", "--yara-file", filename),
            )
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.remove(filename)

        assert rc == 0
        assert out.count(b"\n") > 4


class TestLinuxVmayarascanYaraString:
    def test_linux_generic_vmayarascan_yara_string(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.vmayarascan.VmaYaraScan",
            image,
            volatility,
            python,
            pluginargs=("--pid", "1", "--yara-string", "ELF"),
        )

        assert rc == 0
        assert out.count(b"\n") > 10


class TestLinuxPageCacheFiles:
    def test_linux_specific_page_cache_files(self, volatility, python):
        image = LinuxSamples.LINUX_GENERIC.value.path
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.pagecache.Files",
            image,
            volatility,
            python,
            pluginargs=("--find", "/etc/passwd"),
        )

        assert rc == 0
        assert out.count(b"\n") > 4

        # inode_num inode_addr ... file_path
        assert re.search(
            rb"146829\s0x88001ab5c270.*?/etc/passwd",
            out,
        )


class TestLinuxPageCacheInodepages:
    def test_linux_specific_page_cache_inodepages(self, volatility, python):
        image = LinuxSamples.LINUX_GENERIC.value.path
        inode_address = hex(0x88001AB5C270)
        inode_dump_filename = f"inode_{inode_address}.dmp"

        rc, out, _err = test_volatility.runvol_plugin(
            "linux.pagecache.InodePages",
            image,
            volatility,
            python,
            pluginargs=("--inode", inode_address),
        )

        assert rc == 0
        assert out.count(b"\n") > 4

        # PageVAddr PagePAddr MappingAddr .. DumpSafe
        assert re.search(
            rb"0xea000054c5f8\s0x18389000\s0x88001ab5c3b0.*?True",
            out,
        )

        try:
            rc, out, _err = test_volatility.runvol_plugin(
                "linux.pagecache.InodePages",
                image,
                volatility,
                python,
                pluginargs=("--inode", inode_address, "--dump"),
            )

            assert rc == 0
            assert out.count(b"\n") >= 4

            assert os.path.exists(inode_dump_filename)
            with open(inode_dump_filename, "rb") as fp:
                inode_contents = fp.read()
            assert inode_contents.count(b"\n") > 30
            assert inode_contents.count(b"root:x:0:0:root:/root:/bin/bash") > 0
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.remove(inode_dump_filename)


class TestLinuxCheckAfinfo:
    def test_linux_generic_check_afinfo(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.check_afinfo.Check_afinfo", image, volatility, python
        )

        # linux-sample-1.bin has no suspicious results.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxCheckModules:
    def test_linux_generic_check_modules(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.check_modules.Check_modules", image, volatility, python
        )

        # linux-sample-1.bin has no suspicious results.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxEbpf:
    def test_linux_generic_ebpf_progs(self, image, volatility, python):
        rc, out, err = test_volatility.runvol_plugin(
            "linux.ebpf.EBPF",
            image,
            volatility,
            python,
            globalargs=("-vvv",),
        )

        if rc != 0 and err.count(b"Unsupported kernel") > 0:
            # The linux-sample-1.bin kernel implementation isn't supported.
            # However, we can still check that the plugin requirements are met.
            return None

        assert rc == 0
        assert out.count(b"\n") > 4


class TestLinuxIomem:
    def test_linux_generic_iomem(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.iomem.IOMem", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"\n") > 100


class TestLinuxKeyboardNotifiers:
    def test_linux_generic_keyboard_notifiers(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.keyboard_notifiers.Keyboard_notifiers",
            image,
            volatility,
            python,
        )

        # linux-sample-1.bin has no suspicious results for this plugin.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxKmesg:
    def test_linux_generic_kmesg(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.kmsg.Kmsg", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"\n") > 100


class TestLinuxNetfilter:
    def test_linux_generic_netfilter(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.netfilter.Netfilter", image, volatility, python
        )

        # linux-sample-1.bin has no suspicious results for this plugin.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxPsscan:
    def test_linux_generic__psscan(self, image, volatility, python):
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.psscan.PsScan", image, volatility, python
        )

        assert rc == 0
        assert out.count(b"\n") > 100


class TestLinuxHiddenModules:
    def test_linux_specific_hidden_modules(self, volatility, python):
        # TODO: this check should be specific, against a distinct infected sample
        image = LinuxSamples.LINUX_GENERIC.value.path
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.malware.hidden_modules.Hidden_modules", image, volatility, python
        )

        # linux-sample-1.bin has no hidden modules.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") >= 4


class TestLinuxIpAddr:
    def test_linux_specific_ip_addr(self, volatility, python):
        image = LinuxSamples.LINUX_GENERIC.value.path
        rc, out, err = test_volatility.runvol_plugin(
            "linux.ip.Addr", image, volatility, python
        )

        assert re.search(
            rb"2\s+eth0\s+00:0c:29:8f:ed:ca\s+False\s+192.168.201.161\s+24\s+global\s+UP",
            out,
        )
        assert re.search(
            rb"2\s+eth0\s+00:0c:29:8f:ed:ca\s+False\s+fe80::20c:29ff:fe8f:edca\s+64\s+link\s+UP",
            out,
        )
        assert out.count(b"\n") >= 8
        assert rc == 0


class TestLinuxIpLink:
    def test_linux_specific_ip_link(self, volatility, python):
        image = LinuxSamples.LINUX_GENERIC.value.path
        rc, out, err = test_volatility.runvol_plugin(
            "linux.ip.Link", image, volatility, python
        )

        assert re.search(
            rb"-\s+lo\s+00:00:00:00:00:00\s+UNKNOWN\s+16436\s+noqueue\s+0\s+LOOPBACK,LOWER_UP,UP",
            out,
        )
        assert re.search(
            rb"-\s+eth0\s+00:0c:29:8f:ed:ca\s+UP\s+1500\s+pfifo_fast\s+1000\s+BROADCAST,LOWER_UP,MULTICAST,UP",
            out,
        )
        assert out.count(b"\n") >= 6
        assert rc == 0


class TestLinuxKallsyms:
    def test_linux_specific_kallsyms(self, volatility, python):
        image = LinuxSamples.LINUX_GENERIC.value.path
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.kallsyms.Kallsyms",
            image,
            volatility,
            python,
            pluginargs=("--modules",),
        )
        # linux-sample-1.bin has no hidden modules.
        # This validates that plugin requirements are met and exceptions are not raised.
        assert rc == 0
        assert out.count(b"\n") > 1000

        # Addr	Type	Size	Exported	SubSystem	ModuleName	SymbolName	Description
        # 0xffffa009eba9	t	28	False	module	usbcore	usb_mon_register	Symbol is in the text (code) section
        assert re.search(
            rb"0xffffa009eba9\s+t\s+28\s+False\s+module\s+usbcore\s+usb_mon_register\s+Symbol is in the text \(code\) section",
            out,
        )


class TestLinuxPscallstack:
    def test_linux_specific_pscallstack(self, volatility, python):
        image = LinuxSamples.LINUX_GENERIC.value.path
        rc, out, _err = test_volatility.runvol_plugin(
            "linux.pscallstack.PsCallStack",
            image,
            volatility,
            python,
            pluginargs=("--pid", "1"),
        )

        assert rc == 0
        assert out.count(b"\n") > 30

        # TID     Comm    Position        Address Value   Name    Type    Module
        # 1       init    39      0x88001f999a40  0xffff81109039  do_select       T       kernel
        assert re.search(
            rb"1\s+init\s+39\s+0x88001f999a40.*?0xffff81109039\s+do_select\s+T\s+kernel",
            out,
        )


class TestLinuxSockscan:
    def test_linux_sockscan(self, volatility, python):
        # designed for linux-sample-1.dmp SHA1:1C3A4627EDCA94A7ADE3414592BEF0E62D7D3BB6
        image = LinuxSamples.LINUX_GENERIC.value.path
        rc, out, err = test_volatility.runvol_plugin(
            "linux.sockscan.Sockscan", image, volatility, python
        )

        # ensure that multiple unix paths for sockets have been found
        assert (
            len(
                re.findall(
                    rb"(/[ -~]+?){1,8}",
                    out,
                )
            )
            >= 10
        )

        # ensure that multiple IPv4 addresses have been found
        assert (
            len(
                re.findall(
                    rb"((25[0-5]|(2[0-4]|1\d|[1-9]|)\d)\.?\b){4}",
                    out,
                )
            )
            >= 10
        )

        assert out.count(b"\n") >= 50
        assert rc == 0
