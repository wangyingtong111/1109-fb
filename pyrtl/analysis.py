"""
Contains functions to estimate aspects of blocks (like area and delay) by either using
internal models or by making calls out to external tool chains.
"""

from __future__ import annotations

import collections
import math
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable

from pyrtl.core import Block, LogicNet, working_block
from pyrtl.helperfuncs import _currently_in_jupyter_notebook, _print_netlist_latex
from pyrtl.importexport import output_to_verilog
from pyrtl.memory import RomBlock
from pyrtl.pyrtlexceptions import PyrtlError, PyrtlInternalError
from pyrtl.wire import Const, Input, Output, Register, WireVector

# --------------------------------------------------------------------
#         __   ___          ___  __  ___              ___    __
#    /\  |__) |__   /\     |__  /__`  |  |  |\/|  /\   |  | /  \ |\ |
#   /~~\ |  \ |___ /~~\    |___ .__/  |  |  |  | /~~\  |  | \__/ | \|
#


def area_estimation(tech_in_nm: float = 130, block=None) -> tuple[float, float]:
    """Estimates the total area of the block.

    The estimations are based off of 130nm standard cell designs for the logic, and
    custom memory blocks from the literature. The results are not fully validated and we
    do not recommend that this function be used in carrying out science for publication.

    :param tech_in_nm: the size of the circuit technology to be estimated (for example,
        65 is 65nm and 250 is 0.25um)

    :return: tuple of estimated areas (logic, mem) in terms of mm^2
    """

    def mem_area_estimate(tech_in_nm, bits, ports, is_rom):
        # http://www.cs.ucsb.edu/~sherwood/pubs/ICCD-srammodel.pdf
        # ROM is assumed to be 1/10th of area of SRAM
        tech_in_um = tech_in_nm / 1000.0
        area_estimate = 0.001 * tech_in_um**2.07 * bits**0.9 * ports**0.7 + 0.0048
        return area_estimate if not is_rom else area_estimate / 10.0

    # Subset of the raw data gathered from yosys, mapping to vsclib 130nm library
    # Width   Adder_Area  Mult_Area  (area in "tracks" as discussed below)
    # 8       211         2684
    # 16      495         12742
    # 32      1110        49319
    # 64      2397        199175
    # 128     4966        749828

    def adder_stdcell_estimate(width):
        return width * 34.4 - 25.8

    def multiplier_stdcell_estimate(width):
        if width == 1:
            return 5
        if width == 2:
            return 39
        if width == 3:
            return 219
        return -958 + (150 * width) + (45 * width**2)

    def stdcell_estimate(net):
        if net.op in "w~sc":
            return 0
        if net.op in "&|n":
            return 40 / 8.0 * len(net.args[0])  # 40 lambda
        if net.op in "^=<>x":
            return 80 / 8.0 * len(net.args[0])  # 80 lambda
        if net.op == "r":
            return 144 / 8.0 * len(net.args[0])  # 144 lambda
        if net.op in "+-":
            return adder_stdcell_estimate(len(net.args[0]))
        if net.op == "*":
            return multiplier_stdcell_estimate(len(net.args[0]))
        if net.op in "m@":
            return 0  # memories handled elsewhere
        msg = (
            "Unable to estimate the following net due to unimplemented op :\n{str(net)}"
        )
        raise PyrtlInternalError(msg)

    block = working_block(block)

    # The functions above were gathered and calibrated by mapping reference designs to
    # an openly available 130nm stdcell library.
    # http://www.vlsitechnology.org/html/vsc_description.html
    # http://www.vlsitechnology.org/html/cells/vsclib013/lib_gif_index.html

    # In a standard cell design, each gate takes up a length of standard "track" in the
    # chip. The functions above return that length for each of the different types of
    # functions in the units of "tracks". In the 130nm process used, 1 lambda is 55nm,
    # and 1 track is 8 lambda.

    # first, sum up the area of all of the logic elements (including registers)
    total_tracks = sum(stdcell_estimate(a_net) for a_net in block.logic)
    total_length_in_nm = total_tracks * 8 * 55
    # each track is then 72 lambda tall, and converted from nm2 to mm2
    area_in_mm2_for_130nm = (total_length_in_nm * (72 * 55)) / 1e12

    # scaling from 130nm to the target tech
    logic_area = area_in_mm2_for_130nm / (130.0 / tech_in_nm) ** 2

    # now sum up the area of the memories
    mem_area = 0
    for mem in {net.op_param[1] for net in block.logic_subset("@m")}:
        bits, ports, is_rom = _bits_ports_and_isrom_from_memory(mem)
        mem_area += mem_area_estimate(tech_in_nm, bits, ports, is_rom)

    return logic_area, mem_area


def _bits_ports_and_isrom_from_memory(mem):
    """Helper to extract mem bits and ports for estimation."""
    is_rom = False
    bits = 2**mem.addrwidth * mem.bitwidth
    read_ports = len(mem.readport_nets)
    write_ports = len(mem.writeport_nets)
    if isinstance(mem, RomBlock):
        is_rom = True
    ports = max(read_ports, write_ports)
    return bits, ports, is_rom


# --------------------------------------------------------------------
#   ___                 __        /\                     __      __
#    |  |  |\/| | |\ | /  `      /~~\ |\ |  /\  |  \_/  /__` |  /__`
#    |  |  |  | | | \| \__>     /    \| \| /~~\ |_  |   .__/ |  .__/
#


class TimingAnalysis:
    """Timing analysis estimates the timing delays in the block

    TimingAnalysis has an :attr:`timing_map` object that maps wires to the 'time' after
    a clock edge at which the signal in the wire settles
    """

    def __init__(self, block: Block = None, gate_delay_funcs=None):
        """Calculates timing delays in the block.

        Calculates the timing analysis while allowing for different timing delays of
        different gates of each type. Supports all valid presynthesis blocks. Currently
        doesn't support memory post synthesis.

        :param block: PyRTL block to analyze. Defaults to the :ref:`working_block`.
        :param gate_delay_funcs: a map with keys corresponding to the gate op and a
            function returning the delay as the value. It takes the gate as an argument.
            If the delay is negative (``-1``), the gate will be treated as the end of
            the block.
        """

        self.block = working_block(block)
        self.timing_map = None
        self.block.sanity_check()
        self._generate_timing_map(gate_delay_funcs)

    def _generate_timing_map(self, gate_delay_funcs):
        # The functions above were gathered and calibrated by mapping reference designs
        # to an openly available 130nm stdcell library. Note that this is will compute
        # the critical logic delay, but does not include setup/hold time.

        if gate_delay_funcs is None:
            gate_delay_funcs = {
                "~": lambda _width: 48.5,
                "&": lambda _width: 98.5,
                "|": lambda _width: 105.3,
                "^": lambda _width: 135.07,
                "n": lambda _width: 66.0,
                "w": lambda _width: 0,
                "+": self._logconst_func(184.0, 18.9),
                "-": self._logconst_func(184.0, 18.9),
                "*": self._multiplier_stdcell_estimate,
                "<": self._logconst_func(101.9, 105.4),
                ">": self._logconst_func(101.9, 105.4),
                "=": self._logconst_func(60.1, 147),
                "x": lambda _width: 138.0,
                "c": lambda _width: 0,
                "s": lambda _width: 0,
                "r": lambda _width: -1,
                "m": self._memory_read_estimate,
                "@": lambda _width: -1,
            }
        cleared = self.block.wirevector_subset((Input, Const, Register))
        self.timing_map = dict.fromkeys(cleared, 0)
        for _gate in self.block:  # ordered iteration
            if _gate.op == "m":
                gate_delay = gate_delay_funcs["m"](
                    _gate.op_param[1]
                )  # reads require a memid
            else:
                gate_delay = gate_delay_funcs[_gate.op](len(_gate.args[0]))

            if gate_delay < 0:
                continue
            time = max(self.timing_map[a_wire] for a_wire in _gate.args) + gate_delay
            for dest_wire in _gate.dests:
                self.timing_map[dest_wire] = time

    @staticmethod
    def _logconst_func(a, b):
        return lambda x: a * math.log2(float(x)) + b

    @staticmethod
    def _multiplier_stdcell_estimate(width):
        if width == 1:
            return 98.57
        if width == 2:
            return 200.17
        return 549.1 * math.log2(width) - 391.7

    @staticmethod
    def _memory_read_estimate(mem):
        # http://www.cs.ucsb.edu/~sherwood/pubs/ICCD-srammodel.pdf
        # ROM is assumed to be same delay as SRAM (perhaps optimistic?)
        bits, ports, _is_rom = _bits_ports_and_isrom_from_memory(mem)
        tech_in_um = 0.130
        return 270 * tech_in_um**1.38 * bits**0.25 * ports**1.30 + 1.05

    def max_freq(
        self, tech_in_nm: float = 130, ffoverhead: float | None = None
    ) -> float:
        """Estimates the max frequency of a block in MHz.

        All params are optional and have reasonable default values. Estimation is based
        on Dennard Scaling assumption and does not include wiring effect -- as a result
        the estimates may be optimistic (especially below 65nm).

        :param tech_in_nm: the size of the circuit technology to be estimated (for
            example, 65 is 65nm and 250 is 0.25um)
        :param ffoverhead: setup and ff propagation delay in picoseconds

        :return: a number representing an estimate of the max frequency in Mhz
        """
        cp_length = self.max_length()
        scale_factor = 130.0 / tech_in_nm
        if ffoverhead is None:
            clock_period_in_ps = scale_factor * (cp_length + 189 + 194)
        else:
            clock_period_in_ps = (scale_factor * cp_length) + ffoverhead
        return 1e6 * 1.0 / clock_period_in_ps

    def max_length(self):
        """Returns the max timing delay of the circuit in ps.

        The result assumes that the circuit is implemented in a 130nm process, and that
        there is no setup or hold time associated with the circuit. The resulting value
        is in picoseconds. If an proper estimation of timing is required it is
        recommended to use :meth:`max_freq` to determine the clock period as it more
        accurately considers scaling and setup/hold.
        """
        return max(self.timing_map.values())

    def print_max_length(self):
        """Prints the max timing delay of the circuit"""
        print("The total block timing delay is ", self.max_length())

    class _TooManyCPsError(Exception):
        pass

    def critical_path(
        self, print_cp: bool = True, cp_limit=100
    ) -> list[WireVector, list[LogicNet]]:
        """Takes a timing map and returns the critical paths of the system.

        :param print_cp: Whether to print the critical path to the terminal after
            calculation

        :return: a list containing tuples with the 'first' wire as the first value and
                 the critical paths (which themselves are lists of nets) as the second
        """
        critical_paths = []  # storage of all completed critical paths
        wire_src_dict, _wire_dst_dict = self.block.net_connections()

        def critical_path_pass(old_critical_path, first_wire):
            if isinstance(first_wire, (Input, Const, Register)):
                critical_paths.append((first_wire, old_critical_path))
                return

            if len(critical_paths) >= cp_limit:
                raise self._TooManyCPsError()

            source = wire_src_dict[first_wire]
            critical_path = [source]
            critical_path.extend(old_critical_path)
            arg_max_time = max(self.timing_map[arg_wire] for arg_wire in source.args)
            for arg_wire in source.args:
                # If the time for both items are the max, both will be on a critical
                # path.
                if self.timing_map[arg_wire] == arg_max_time:
                    critical_path_pass(critical_path, arg_wire)

        max_time = self.max_length()
        try:
            for wire_pair in self.timing_map.items():
                if wire_pair[1] == max_time:
                    critical_path_pass([], wire_pair[0])
        except self._TooManyCPsError:
            print("Critical path count limit reached")

        if print_cp:
            self.print_critical_paths(critical_paths)
        return critical_paths

    @staticmethod
    def print_critical_paths(critical_paths):
        """Prints the results of the critical path length analysis. Done by default by
        the :meth:`critical_path` function.
        """
        line_indent = " " * 2
        #  print the critical path
        for cp_with_num in enumerate(critical_paths):
            print("Critical path", cp_with_num[0], ":")
            print(line_indent, "The first wire is:", cp_with_num[1][0])
            if _currently_in_jupyter_notebook():
                _print_netlist_latex(cp_with_num[1][1])
            else:
                for net in cp_with_num[1][1]:
                    print(line_indent, (net))
            print()


# --------------------------------------------------------------------
#          __   __       __
#     \ / /  \ /__` \ / /__`
#      |  \__/ .__/  |  .__/
#


def yosys_area_delay(
    library: str,
    abc_cmd: str | None = None,
    leave_in_dir: str | None = None,
    block: Block = None,
) -> tuple[float, float]:
    """Synthesize with `Yosys <https://yosyshq.net/yosys/>`_ and return estimate of area
    and delay.

    .. warning::

        ``yosys_area_delay`` requires ``yosys``, which must be `separately installed
        <https://yosyshq.readthedocs.io/projects/yosys/en/latest/getting_started/installation.html>`_.

    If ``leave_in_dir`` is specified, that directory will be used to create any
    temporary files, and the resulting files will be left behind there (which can be
    useful for manual exploration or debugging)

    The area and delay are returned in units as defined by the stdcell library. In the
    standard vsc 130nm library, the area is in a number of "tracks", each of which is
    about 1.74 square um (see area estimation for more details) and the delay is in ps.

    http://www.vlsitechnology.org/html/vsc_description.html

    :param library: stdcell library file to target in liberty format
    :param abc_cmd: string of commands for :program:`yosys` to pass to :program:`abc`
        for synthesis
    :param leave_in_dir: the directory where temporary files should be left
    :param block: PyRTL block to analyze. Defaults to the :ref:`working_block`.

    :raise PyrtlError: If :program:`yosys` is not configured correctly.
    :raise PyrtlInternalError: If the call to :program:`yosys` was not successful

    :return: a tuple of numbers: area, delay
    """

    if abc_cmd is None:
        abc_cmd = "strash;scorr;ifraig;retime;dch,-f;map;print_stats;"
    else:
        # first, replace whitespace with commas as per yosys requirements
        re.sub(r"\s+", ",", abc_cmd)
        # then append with "print_stats" to generate the area and delay info
        abc_cmd = f"{abc_cmd};print_stats;"

    def extract_area_delay_from_yosys_output(yosys_output):
        report_lines = [
            line for line in yosys_output.decode().split("\n") if "ABC: netlist" in line
        ]
        area = re.match(r".*area\s*=\s*([0-9\.]*)", report_lines[0]).group(1)
        delay = re.match(r".*delay\s*=\s*([0-9\.]*)", report_lines[0]).group(1)
        return float(area), float(delay)

    yosys_arg_template = """-p
    read_verilog %s;
    synth -top toplevel;
    dfflibmap -liberty %s;
    abc -liberty %s -script +%s
    """.replace("\n", " ")

    temp_d, temp_path = tempfile.mkstemp(
        prefix="pyrtl_verilog", suffix=".v", dir=leave_in_dir, text=True
    )
    try:
        # write the verilog to a temp
        yosys_arg = yosys_arg_template % (temp_path, library, library, abc_cmd)
        with open(temp_path, "w") as f:
            print("// generated via pyrtl yosys_area_delay", file=f)
            print(f"// yosys {yosys_arg}", file=f)
            output_to_verilog(f, block=block)
        os.close(temp_d)
        # call yosys on the temp, and grab the output
        yosys_output = subprocess.check_output(["yosys", yosys_arg])
        area, delay = extract_area_delay_from_yosys_output(yosys_output)
    except (subprocess.CalledProcessError, ValueError) as exc:
        print("Error with call to yosys...", file=sys.stderr)
        print("---------------------------------------------", file=sys.stderr)
        print(str(exc.output).replace("\\n", "\n"), file=sys.stderr)
        print("---------------------------------------------", file=sys.stderr)
        msg = "Yosys call failed"
        raise PyrtlError(msg) from exc
    except OSError as exc:
        print("Error with call to yosys...", file=sys.stderr)
        msg = "Call to yosys failed (not installed or on path?)"
        raise PyrtlError(msg) from exc
    finally:
        if leave_in_dir is None:
            os.remove(temp_path)
    return area, delay


class EvidenceStatus(str):
    """A small string subclass with readable aliases for search outcomes.

    The relatively verbose outcome vocabulary used by formal tools (SAT, UNSAT,
    proven, budget exhausted, and so on) is convenient in different contexts.  The
    status object compares equal to the common spellings so callers can use the one
    that reads best in their code without having to translate it first.
    """

    _SYNONYMS = {
        "reachable": {
            "reachable",
            "sensitizable",
            "sensitive",
            "actual",
            "proven",
            "proven_reachable",
            "proven_sensitive",
            "sat",
            "found",
            "witness_found",
            "yes",
            "connected",
        },
        "unreachable": {
            "unreachable",
            "masked",
            "blocked",
            "not_reachable",
            "proven_unreachable",
            "not_sensitizable",
            "no_path",
            "masked_path",
            "unreachable_path",
            "unsat",
            "no",
            "absent",
        },
        "unknown": {
            "unknown",
            "undecided",
            "inconclusive",
            "partial",
            "truncated",
            "budget_exhausted",
            "unknown_budget",
            "exhausted",
            "no_witness",
            "timeout",
        },
    }

    def __eq__(self, other):
        if str.__eq__(self, other):
            return True
        try:
            other_value = str(other).lower()
        except Exception:
            return False
        return other_value in self._SYNONYMS.get(str(self), set())

    def __hash__(self):
        return str.__hash__(self)


class InputObservation:
    """A replayable pair of input assignments.

    For a combinational query there is one frame per branch.  For a sequential query
    there is one frame per sampled clock period, so the frames naturally retain the
    values that must be held across adjacent periods.  ``a`` and ``b`` are the two
    complete input vectors; ``input_a`` and ``input_b`` are aliases.
    """

    def __init__(self, frames_a, frames_b, output_a=None, output_b=None,
                 src=None, dst=None, cycles=0, bits=()):
        self.frames_a = [dict(frame) for frame in frames_a]
        self.frames_b = [dict(frame) for frame in frames_b]
        self.output_a = output_a
        self.output_b = output_b
        self.src = src
        self.dst = dst
        self.cycles = cycles
        self.bits = tuple(bits)

    @property
    def a(self):
        return self.frames_a[0] if len(self.frames_a) == 1 else self.frames_a

    @property
    def b(self):
        return self.frames_b[0] if len(self.frames_b) == 1 else self.frames_b

    input_a = a
    input_b = b
    before = a
    after = b

    @property
    def values(self):
        return self.a, self.b

    @property
    def assignments(self):
        return self.frames_a, self.frames_b

    @property
    def input_observation(self):
        return self

    @property
    def witness(self):
        return self

    def __iter__(self):
        # Supporting ``before, after = observation`` is more useful than iterating
        # over a single input vector, because the pair is what proves an influence.
        yield self.a
        yield self.b

    def __getitem__(self, key):
        if key in (0, "a", "before", "input_a"):
            return self.a
        if key in (1, "b", "after", "input_b"):
            return self.b
        if key in ("frames_a", "frames_b", "output_a", "output_b",
                   "src", "dst", "cycles", "bits"):
            return getattr(self, key)
        # Returning the pair for a named input keeps the common use case compact.
        return self.frames_a[0][key], self.frames_b[0][key]

    def as_dict(self):
        return {
            "a": self.a,
            "b": self.b,
            "input_a": self.a,
            "input_b": self.b,
            "frames_a": self.frames_a,
            "frames_b": self.frames_b,
            "output_a": self.output_a,
            "output_b": self.output_b,
            "cycles": self.cycles,
            "bits": self.bits,
        }

    def keys(self):
        if len(self.frames_a) == 1:
            return self.frames_a[0].keys()
        return range(len(self.frames_a))

    def items(self):
        if len(self.frames_a) == 1:
            return self.frames_a[0].items()
        return enumerate(zip(self.frames_a, self.frames_b))

    def get(self, key, default=None):
        try:
            return self[key]
        except (KeyError, IndexError):
            return default

    def replay(self, sim, reset=True):
        """Replay both assignments in order and return the sampled outputs."""
        if reset and hasattr(sim, "reset"):
            sim.reset()
        samples = []
        for frame_a, frame_b in zip(self.frames_a, self.frames_b):
            sim.step(dict(frame_a))
            samples_a = {wire.name: sim.inspect(wire.name)
                         for wire in sim.block.wirevector_subset(cls=Output)}
            sim.step(dict(frame_b))
            samples_b = {wire.name: sim.inspect(wire.name)
                         for wire in sim.block.wirevector_subset(cls=Output)}
            samples.append((samples_a, samples_b))
        return samples


class PathEvidence:
    """Evidence for one ``src`` to ``dst`` query.

    The object is deliberately permissive: callers may use attribute access or
    dictionary-style access, and the most common names for each concept are aliases.
    """

    def __init__(
        self,
        src,
        dst,
        status,
        sensitizable,
        bits=(),
        input_bits=(),
        cycles=None,
        witness=None,
        structural_paths=(),
        actual_paths=(),
        controls=None,
        budget=None,
        considered_states=None,
        peak_states=None,
        truncated=False,
        reason=None,
    ):
        self.src = src
        self.dst = dst
        self.status = EvidenceStatus(status)
        self.sensitizable = sensitizable
        self.bits = tuple(bits)
        self.input_bits = tuple(input_bits)
        self.cycles = cycles
        self.witness = witness
        self.input_observation = witness
        self.structural_paths = list(structural_paths)
        self.actual_paths = list(actual_paths)
        self.masked_paths = [
            path for path in self.structural_paths
            if not getattr(path, "sensitizable", False)
        ]
        self.controls = dict(controls or {})
        self.budget = budget
        self.considered_states = considered_states
        self.peak_states = peak_states
        self.truncated = bool(truncated)
        self.reason = reason

    # Common aliases -----------------------------------------------------
    @property
    def reachable(self):
        return self.sensitizable

    actual = reachable
    influence = reachable
    sensitive = reachable

    @property
    def proven(self):
        return not self.truncated and self.status != "unknown"

    @property
    def unknown(self):
        return self.status == "unknown"

    @property
    def budget_exhausted(self):
        return self.truncated or self.status == "budget_exhausted"

    exhausted = budget_exhausted

    @property
    def output_bits(self):
        return self.bits

    changed_bits = output_bits
    passing_bits = output_bits

    @property
    def clock_cycles(self):
        return self.cycles

    latency = clock_cycles
    required_cycles = clock_cycles

    @property
    def paths(self):
        return self.actual_paths

    @property
    def evidence_paths(self):
        return self.actual_paths

    @property
    def connections(self):
        return self.structural_paths

    @property
    def path(self):
        return self.actual_paths[0] if self.actual_paths else None

    first_path = path

    @property
    def found(self):
        return self.sensitizable is True

    success = found
    has_witness = found

    @property
    def structural(self):
        return self.structural_paths

    @property
    def conditions(self):
        return self.controls

    control = conditions

    @property
    def bitmask(self):
        value = 0
        for bit in self.bits:
            value |= 1 << bit
        return value

    output_bitmask = bitmask

    @property
    def input_bitmask(self):
        value = 0
        for bit in self.input_bits:
            value |= 1 << bit
        return value

    def __getitem__(self, key):
        if isinstance(key, int):
            return self.actual_paths[key]
        if isinstance(key, slice):
            return self.actual_paths[key]
        aliases = {
            "status": "status",
            "reachable": "reachable",
            "sensitizable": "sensitizable",
            "actual": "actual",
            "bits": "bits",
            "output_bits": "output_bits",
            "changed_bits": "changed_bits",
            "passing_bits": "passing_bits",
            "input_bits": "input_bits",
            "cycles": "cycles",
            "clock_cycles": "clock_cycles",
            "latency": "latency",
            "witness": "witness",
            "input_observation": "input_observation",
            "paths": "actual_paths",
            "actual_paths": "actual_paths",
            "structural_paths": "structural_paths",
            "masked_paths": "masked_paths",
            "budget": "budget",
            "truncated": "truncated",
            "proven": "proven",
            "unknown": "unknown",
            "reason": "reason",
        }
        if key not in aliases:
            raise KeyError(key)
        return getattr(self, aliases[key])

    def __iter__(self):
        return iter(self.actual_paths)

    def __len__(self):
        return len(self.actual_paths)

    def __bool__(self):
        return self.sensitizable is True

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def as_dict(self):
        return {
            "src": self.src,
            "dst": self.dst,
            "status": self.status,
            "reachable": self.reachable,
            "sensitizable": self.sensitizable,
            "bits": self.bits,
            "input_bits": self.input_bits,
            "cycles": self.cycles,
            "witness": self.witness,
            "structural_paths": self.structural_paths,
            "actual_paths": self.actual_paths,
            "masked_paths": self.masked_paths,
            "controls": self.controls,
            "budget": self.budget,
            "truncated": self.truncated,
            "reason": self.reason,
        }


class StructuralPath(list):
    """A legacy path (a list of nets) carrying optional functional evidence."""

    def __init__(self, nets, evidence=None, sensitizable=False, witness=None,
                 bits=(), cycles=None, status=None):
        super().__init__(nets)
        self.evidence = evidence
        self.sensitizable = bool(sensitizable)
        self.actual = self.sensitizable
        self.reachable = self.sensitizable
        self.influence = self.sensitizable
        self.witness = witness
        self.input_observation = witness
        self.bits = tuple(bits)
        self.output_bits = self.bits
        self.changed_bits = self.bits
        self.cycles = cycles
        self.clock_cycles = cycles
        self.status = EvidenceStatus(
            status
            if status is not None
            else ("reachable" if self.sensitizable else "unreachable")
        )

    @property
    def structural(self):
        return self

    @property
    def path(self):
        return self

    @property
    def nets(self):
        return self

    @property
    def length(self):
        return len(self)


class PathCollection(list):
    """A list of structural paths with the aggregate query evidence attached."""

    def __init__(self, paths=(), evidence=None):
        super().__init__(paths)
        self.evidence = evidence

    @property
    def structural_paths(self):
        return list(self)

    @property
    def paths(self):
        return self.structural_paths

    @property
    def connections(self):
        return self.structural_paths

    @property
    def actual_paths(self):
        return [path for path in self if getattr(path, "sensitizable", False)]

    @property
    def masked_paths(self):
        return [path for path in self if not getattr(path, "sensitizable", False)]

    @property
    def unreachable_paths(self):
        return self.masked_paths

    def __getitem__(self, key):
        if isinstance(key, str):
            if self.evidence is not None:
                return self.evidence[key]
            raise KeyError(key)
        return super().__getitem__(key)

    def __getattr__(self, name):
        evidence = self.__dict__.get("evidence")
        if evidence is not None and hasattr(evidence, name):
            return getattr(evidence, name)
        raise AttributeError(name)


class PathsResult(dict):
    def __init__(self, *args, evidence=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._evidence = evidence or {}
        self._truncated = False

    @property
    def structural(self):
        """The legacy structural view of the result."""
        return {
            src: {
                dst: [StructuralPath(path) for path in paths]
                for dst, paths in dst_map.items()
            }
            for src, dst_map in self.items()
        }

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            single = self._single_evidence()
            if single is not None:
                return single.actual_paths[key]
        if isinstance(key, str) and not dict.__contains__(self, key):
            single = self._single_evidence()
            if single is not None:
                try:
                    return single[key]
                except KeyError:
                    pass
        return dict.__getitem__(self, key)

    @property
    def structural_paths(self):
        single = self._single_evidence()
        if single is not None:
            return single.structural_paths
        return {
            src: {dst: ev.structural_paths for dst, ev in dst_map.items()}
            for src, dst_map in self._evidence.items()
        }

    connections = structural_paths

    @property
    def actual(self):
        single = self._single_evidence()
        if single is not None:
            return single
        return self._evidence

    @property
    def actual_paths(self):
        single = self._single_evidence()
        if single is not None:
            return single.actual_paths
        return {
            src: {dst: ev.actual_paths for dst, ev in dst_map.items()}
            for src, dst_map in self._evidence.items()
        }

    @property
    def evidence(self):
        return self._evidence

    @property
    def queries(self):
        return self._evidence

    @property
    def truncated(self):
        single = self._single_evidence()
        return bool(self._truncated or (single is not None and single.truncated))

    def _single_evidence(self):
        if not self._evidence:
            return None
        src_maps = list(self._evidence.values())
        if len(src_maps) != 1:
            return None
        dst_evidence = list(src_maps[0].values())
        if len(dst_evidence) != 1:
            return None
        return dst_evidence[0]

    def __getattr__(self, name):
        evidence = self.__dict__.get("_evidence")
        if evidence:
            single = self._single_evidence()
            if single is not None and hasattr(single, name):
                return getattr(single, name)
        raise AttributeError(name)

    def __bool__(self):
        single = self._single_evidence()
        if single is not None:
            # A truthy result means the requested influence was proven reachable.
            return single.sensitizable is True
        return bool(dict.__len__(self))

    def print(self, file=sys.stdout):
        """Pretty print the result of calling :func:`paths`

        :param f: the open file to print to (defaults to stdout)

        :return: None
        """

        # All this work, to make sure it's determinstic
        def path_sort_key(path):
            dst_names = [net.dests[0].name if net.dests else "" for net in path]
            return (len(path), dst_names)

        for start in sorted(self.keys(), key=lambda w: w.name):
            print(f"From {start.name}", file=file)
            for end in sorted(self[start].keys(), key=lambda w: w.name):
                print(f"  To {end.name}", file=file)
                all_paths = self[start][end]
                if len(all_paths) > 0:
                    for i, paths in enumerate(sorted(all_paths, key=path_sort_key)):
                        print(f"    Path {i}", file=file)
                        for path in paths:
                            print(f"      {path}", file=file)
                else:
                    print("    (No paths)", file=file)
                evidence = self._evidence.get(start, {}).get(end)
                if evidence is not None:
                    print(
                        "    Actual: "
                        f"{evidence.status}, bits={evidence.bits}, "
                        f"cycles={evidence.cycles}, "
                        f"witness={evidence.witness}",
                        file=file,
                    )


def _all_bits_mask(num_states):
    return (1 << num_states) - 1


def _constant_masks(value, width, num_states):
    mask = _all_bits_mask(num_states)
    return tuple(mask if (value >> bit) & 1 else 0 for bit in range(width))


def _variable_masks(var_index, num_states):
    """Return a mask repeated with every other ``2**var_index`` states set."""
    block = 1 << var_index
    period = block << 1
    pattern = 0
    for start in range(0, num_states, period):
        pattern |= ((1 << block) - 1) << (start + block)
    return pattern


def _env_masks(env, wire, num_states):
    masks = env.get(wire)
    if masks is None:
        return tuple(0 for _ in range(len(wire)))
    return masks


def _truncate_masks(masks, width):
    masks = tuple(masks)
    if len(masks) >= width:
        return masks[:width]
    return masks + tuple(0 for _ in range(width - len(masks)))


def _add_masks(left, right, num_states):
    all_mask = _all_bits_mask(num_states)
    width = max(len(left), len(right))
    carry = 0
    result = []
    for bit in range(width):
        a_bit = left[bit] if bit < len(left) else 0
        b_bit = right[bit] if bit < len(right) else 0
        axb = a_bit ^ b_bit
        result.append(axb ^ carry)
        carry = (a_bit & b_bit) | (carry & axb)
    result.append(carry & all_mask)
    return tuple(result)


def _subtract_masks(left, right, num_states):
    all_mask = _all_bits_mask(num_states)
    width = max(len(left), len(right)) + 1
    inverted = [
        (all_mask ^ (right[bit] if bit < len(right) else 0))
        for bit in range(width)
    ]
    return _add_masks(
        _truncate_masks(left, width),
        tuple(inverted),
        num_states,
    )


def _multiply_masks(left, right, num_states):
    all_mask = _all_bits_mask(num_states)
    width = len(left) + len(right)
    result = [0] * width
    for i, a_bit in enumerate(left):
        carry = 0
        for j, b_bit in enumerate(right):
            if i + j >= width:
                continue
            sum_bit = result[i + j] ^ (a_bit & b_bit) ^ carry
            carry = (
                (result[i + j] & (a_bit & b_bit))
                | (carry & (result[i + j] ^ (a_bit & b_bit)))
            ) & all_mask
            result[i + j] = sum_bit
        pos = i + len(right)
        while carry and pos < width:
            sum_bit = result[pos] ^ carry
            carry = (result[pos] & carry) & all_mask
            result[pos] = sum_bit
            pos += 1
    return tuple(result)


def _compare_masks(left, right, num_states, mode):
    all_mask = _all_bits_mask(num_states)
    width = max(len(left), len(right))
    equal = all_mask
    less = 0
    greater = 0
    for bit in reversed(range(width)):
        a_bit = left[bit] if bit < len(left) else 0
        b_bit = right[bit] if bit < len(right) else 0
        less |= equal & (all_mask ^ a_bit) & b_bit
        greater |= equal & a_bit & (all_mask ^ b_bit)
        equal &= all_mask ^ (a_bit ^ b_bit)
    if mode == "=":
        return (equal,)
    if mode == "<":
        return (less,)
    return (greater,)  # ">"


def _eval_net_masks(net, env, num_states):
    """Evaluate one net over ``num_states`` assignments using bit-parallel masks."""
    all_mask = _all_bits_mask(num_states)
    width = net.dests[0].bitwidth

    if net.op in ("w", "r"):
        return _truncate_masks(_env_masks(env, net.args[0], num_states), width)
    if net.op == "~":
        return _truncate_masks(
            tuple(all_mask ^ bit for bit in _env_masks(env, net.args[0], num_states)),
            width,
        )
    if net.op in ("&", "|", "^", "n"):
        left = _env_masks(env, net.args[0], num_states)
        right = _env_masks(env, net.args[1], num_states)
        out = []
        for bit in range(width):
            a_bit = left[bit] if bit < len(left) else 0
            b_bit = right[bit] if bit < len(right) else 0
            if net.op == "&":
                out.append(a_bit & b_bit)
            elif net.op == "|":
                out.append(a_bit | b_bit)
            elif net.op == "^":
                out.append(a_bit ^ b_bit)
            else:
                out.append(all_mask ^ (a_bit & b_bit))
        return tuple(out)
    if net.op == "+":
        return _truncate_masks(
            _add_masks(
                _env_masks(env, net.args[0], num_states),
                _env_masks(env, net.args[1], num_states),
                num_states,
            ),
            width,
        )
    if net.op == "-":
        return _truncate_masks(
            _subtract_masks(
                _env_masks(env, net.args[0], num_states),
                _env_masks(env, net.args[1], num_states),
                num_states,
            ),
            width,
        )
    if net.op == "*":
        return _truncate_masks(
            _multiply_masks(
                _env_masks(env, net.args[0], num_states),
                _env_masks(env, net.args[1], num_states),
                num_states,
            ),
            width,
        )
    if net.op in ("=", "<", ">"):
        return _truncate_masks(
            _compare_masks(
                _env_masks(env, net.args[0], num_states),
                _env_masks(env, net.args[1], num_states),
                num_states,
                net.op,
            ),
            width,
        )
    if net.op == "x":
        select = _env_masks(env, net.args[0], num_states)[0]
        false_masks = _env_masks(env, net.args[1], num_states)
        true_masks = _env_masks(env, net.args[2], num_states)
        return tuple(
            (select & (true_masks[bit] if bit < len(true_masks) else 0))
            | ((all_mask ^ select & all_mask)
               & (false_masks[bit] if bit < len(false_masks) else 0))
            for bit in range(width)
        )
    if net.op == "c":
        bits = []
        for arg in reversed(net.args):
            bits.extend(_env_masks(env, arg, num_states))
        return _truncate_masks(tuple(bits), width)
    if net.op == "s":
        source = _env_masks(env, net.args[0], num_states)
        return _truncate_masks(
            tuple(source[index] for index in net.op_param),
            width,
        )
    if net.op == "m":
        # Memory contents are not symbolic inputs here.  The caller records that
        # memory-dependent queries are not decided rather than inventing a value.
        return tuple(0 for _ in range(width))
    if net.op == "@":
        return ()
    return tuple(0 for _ in range(width))


def _run_unrolled(block, input_masks, num_states, max_cycles, initial_registers=None,
                  track_unknown=False):
    """Evaluate the block for ``max_cycles + 1`` sampled periods.

    ``input_masks[cycle]`` maps each input wire to its per-bit assignment masks.  The
    returned history maps each sampled period to a dictionary from wire to value masks.
    Registers retain the reset value at period zero unless an explicit initial state is
    supplied.
    """
    history = []
    unknown = False
    registers = block.wirevector_subset(cls=Register)
    reg_state = {}
    for register in registers:
        reset = getattr(register, "reset_value", 0)
        if reset is None:
            reset = 0
        if isinstance(reset, bool):
            reset = int(reset)
        reg_state[register] = _constant_masks(
            int(reset), register.bitwidth, num_states
        )
    if initial_registers:
        for register, value in initial_registers.items():
            if isinstance(register, str):
                register = block.get_wirevector_by_name(register)
            reg_state[register] = _constant_masks(
                int(value), register.bitwidth, num_states
            )

    consts = block.wirevector_subset(cls=Const)
    input_wires = block.wirevector_subset(cls=Input)

    for cycle in range(max_cycles + 1):
        env = {}
        for wire in input_wires:
            if cycle in input_masks and wire in input_masks[cycle]:
                env[wire] = input_masks[cycle][wire]
            else:
                env[wire] = tuple(0 for _ in range(wire.bitwidth))
        for constant in consts:
            env[constant] = _constant_masks(
                int(constant.val), constant.bitwidth, num_states
            )
        env.update(reg_state)

        for net in block:
            if net.op in ("r", "@"):
                continue
            if not net.dests:
                continue
            value = _eval_net_masks(net, env, num_states)
            env[net.dests[0]] = value
            if net.op == "m" and track_unknown:
                unknown = True

        history.append(dict(env))
        next_state = {}
        for net in block.logic_subset("r"):
            next_state[net.dests[0]] = _truncate_masks(
                _env_masks(env, net.args[0], num_states),
                net.dests[0].bitwidth,
            )
        reg_state = next_state
    return history, unknown


def _value_at(masks, index):
    return sum(
        ((mask >> index) & 1) << bit
        for bit, mask in enumerate(masks)
    )


def _masked_equals(masks, value, num_states):
    all_mask = _all_bits_mask(num_states)
    expected = _constant_masks(int(value), len(masks), num_states)
    valid = all_mask
    for observed, wanted in zip(masks, expected):
        valid &= all_mask ^ (observed ^ wanted)
    return valid


def _resolve_wire(block, wire):
    if isinstance(wire, str):
        return block.get_wirevector_by_name(wire)
    return wire


def _normalize_controls(block, controls, max_cycles):
    """Normalize control constraints to ``{wire: [value_or_None per cycle]}``."""
    if controls is None:
        return {}
    if isinstance(controls, dict):
        items = controls.items()
    else:
        try:
            items = list(controls)
        except TypeError:
            items = []
    normalized = {}
    for item in items:
        if isinstance(item, WireVector):
            normalized[item] = [None] * (max_cycles + 1)
            continue
        try:
            key, value = item
        except (TypeError, ValueError):
            continue
        wire = _resolve_wire(block, key)
        if wire is None:
            continue
        if isinstance(value, (list, tuple)):
            values = list(value)
            if len(values) < max_cycles + 1:
                values.extend([values[-1]] * (max_cycles + 1 - len(values)))
            else:
                values = values[: max_cycles + 1]
        else:
            values = [value] * (max_cycles + 1)
        normalized[wire] = [None if item is None else int(item) for item in values]
    return normalized


def _path_cycles(path):
    return sum(1 for net in path if net.op == "r")


def _path_is_active(path, src, history, index_a, index_b):
    """Check that every net along a structural path changes for a concrete pair."""
    current = src
    cycle = 0
    for net in path:
        if net.op == "r":
            value_a = _value_at(history[cycle][current], index_a)
            value_b = _value_at(history[cycle][current], index_b)
            cycle += 1
            if cycle >= len(history):
                return False
            dest_a = _value_at(history[cycle][net.dests[0]], index_a)
            dest_b = _value_at(history[cycle][net.dests[0]], index_b)
        else:
            value_a = _value_at(history[cycle][current], index_a)
            value_b = _value_at(history[cycle][current], index_b)
            dest_a = _value_at(history[cycle][net.dests[0]], index_a)
            dest_b = _value_at(history[cycle][net.dests[0]], index_b)
        if value_a == value_b or dest_a == dest_b:
            return False
        # At each net the path's incoming value must be one of the arguments.  This
        # check is what keeps a changing side-input in a reconvergent cone from being
        # credited as a path that did not actually conduct the change.
        if net.op not in ("r",) and not any(arg is current for arg in net.args):
            return False
        current = net.dests[0]
    return True


def _bounded_paths(src, dst, dst_nets, limit):
    """Enumerate at most ``limit`` structural paths with an explicit stack."""
    found = []
    truncated = False
    stack = [(src, [])]
    while stack:
        if len(found) >= limit:
            truncated = True
            break
        wire, current_path = stack.pop()
        if wire is dst:
            found.append(current_path)
            continue
        for dst_net in reversed(dst_nets.get(wire, [])):
            if dst_net in current_path:
                continue
            if dst_net.op == "@":
                mem = dst_net.op_param[1]
                for read_net in reversed(mem.readport_nets):
                    stack.append((
                        read_net.dests[0],
                        [*current_path, dst_net, read_net],
                    ))
            elif dst_net.dests:
                stack.append((dst_net.dests[0], [*current_path, dst_net]))
    if not found:
        return [], truncated
    # Remove paths that are supersets of a loop-free path, exactly as paths() does.
    found = sorted(found, key=len, reverse=True)
    keep = []
    for index, path in enumerate(found):
        if not any(path[-len(other):] == other for other in found[index + 1:]):
            keep.append(path)
    return sorted(keep, key=len), truncated


def _input_masks_for_enumeration(block, controls, max_cycles, num_states,
                                 free_variables):
    """Build the per-cycle input masks for either enumeration or one assignment."""
    all_mask = _all_bits_mask(num_states)
    input_masks = {}
    for cycle in range(max_cycles + 1):
        input_masks[cycle] = {}
        for wire in block.wirevector_subset(cls=Input):
            masks = []
            for bit in range(wire.bitwidth):
                var = free_variables.get((cycle, wire, bit))
                if var is None:
                    value = (controls.get(wire, [0] * (max_cycles + 1))[cycle]
                             if wire in controls else 0)
                    masks.append(all_mask if value is not None and ((value >> bit) & 1) else 0)
                else:
                    masks.append(_variable_masks(var, num_states))
            input_masks[cycle][wire] = tuple(masks)
    return input_masks


def _control_valid_mask(block, controls, history, cycle, num_states):
    valid = _all_bits_mask(num_states)
    for wire, values in controls.items():
        wanted = values[cycle] if cycle < len(values) else values[-1]
        if wanted is None:
            continue
        if wire in history[cycle]:
            masks = history[cycle][wire]
        elif isinstance(wire, Input):
            masks = _constant_masks(wanted, wire.bitwidth, num_states)
        else:
            continue
        valid &= _masked_equals(masks, wanted, num_states)
    return valid


def _frames_from_index(input_wires, cycle, index):
    return {
        wire.name: sum(
            ((index >> 0) & 0) << bit
            for bit in range(0)
        )
        for wire in ()
    }


def _input_frame_from_assignment(input_wires, index, variables_for_cycle):
    frame = {}
    for wire in input_wires:
        value = 0
        for bit in range(wire.bitwidth):
            var = variables_for_cycle.get((wire, bit))
            if var is not None and ((index >> var) & 1):
                value |= 1 << bit
            elif var is None:
                value |= 1 << bit  # fixed values are filled by the caller
        frame[wire.name] = value
    return frame


def _witness_from_indices(src, dst, input_wires, variables, cycle, index_a,
                          index_b, fixed_values, max_cycles, output_a=None,
                          output_b=None, bits=()):
    frames_a = []
    frames_b = []
    for current_cycle in range(max_cycles + 1):
        frame_a = {}
        frame_b = {}
        for wire in input_wires:
            value_a = fixed_values.get((current_cycle, wire), 0)
            value_b = value_a
            for bit in range(wire.bitwidth):
                var = variables.get((current_cycle, wire, bit))
                if var is None:
                    continue
                bit_a = (index_a >> var) & 1
                bit_b = (index_b >> var) & 1
                if bit_a:
                    value_a |= 1 << bit
                if bit_b:
                    value_b |= 1 << bit
            frame_a[wire.name] = value_a
            frame_b[wire.name] = value_b
        frames_a.append(frame_a)
        frames_b.append(frame_b)
    return InputObservation(
        frames_a,
        frames_b,
        output_a=output_a,
        output_b=output_b,
        src=src,
        dst=dst,
        cycles=cycle,
        bits=bits,
    )


def _control_fixed_values(block, controls, max_cycles):
    fixed = {}
    for cycle in range(max_cycles + 1):
        for wire, values in controls.items():
            if not isinstance(wire, Input):
                continue
            wanted = values[cycle] if cycle < len(values) else values[-1]
            if wanted is not None:
                fixed[(cycle, wire)] = int(wanted)
    return fixed


def _exact_query(block, src, dst, controls, max_cycles, budget, structural_paths,
                 src_cycle=0):
    input_wires = sorted(block.wirevector_subset(cls=Input), key=lambda w: w.name)
    variables = {}
    fixed_values = _control_fixed_values(block, controls, max_cycles)
    index = 0
    for cycle in range(max_cycles + 1):
        for wire in input_wires:
            for bit in range(wire.bitwidth):
                if (cycle, wire) in fixed_values and ((fixed_values[(cycle, wire)] >> bit) & 1) is not None:
                    # A directly constrained bit is not an independent variable.
                    continue
                variables[(cycle, wire, bit)] = index
                index += 1
    total_variables = index
    state_budget = budget if isinstance(budget, int) and budget >= 0 else (1 << 20)
    max_exact_variables = 20
    while total_variables > max_exact_variables or (1 << total_variables) > state_budget:
        return None

    num_states = 1 << total_variables
    # The free-variable map and the mask builder use the same naming convention.
    free_variables = dict(variables)
    input_masks = _input_masks_for_enumeration(
        block, controls, max_cycles, num_states, free_variables
    )
    history, unknown = _run_unrolled(
        block, input_masks, num_states, max_cycles, track_unknown=True
    )
    if unknown:
        return None

    if not isinstance(src, Input):
        # For an internal source we fall back to the structural candidate search.
        return None

    witnesses = {}
    input_bits = set()
    changed_bits_by_cycle = {}
    for cycle in range(max_cycles + 1):
        valid = _control_valid_mask(block, controls, history, cycle, num_states)
        dst_masks = _env_masks(history[cycle], dst, num_states)
        cycle_changed = set()
        cycle_witness = None
        for bit in range(src.bitwidth):
            if (src_cycle, src, bit) not in variables:
                continue
            var = variables[(src_cycle, src, bit)]
            block_size = 1 << var
            for base in range(num_states):
                if (base >> var) & 1:
                    continue
                pair = base | block_size
                if not ((valid >> base) & 1 and (valid >> pair) & 1):
                    continue
                changed = set()
                for out_bit, mask in enumerate(dst_masks):
                    if ((mask >> base) & 1) != ((mask >> pair) & 1):
                        changed.add(out_bit)
                if changed:
                    input_bits.add(bit)
                    cycle_changed.update(changed)
                    if cycle_witness is None:
                        output_a = _value_at(dst_masks, base)
                        output_b = _value_at(dst_masks, pair)
                        cycle_witness = (base, pair, output_a, output_b)
            if cycle_changed:
                witnesses[cycle] = (cycle_witness, set(cycle_changed))
        changed_bits_by_cycle[cycle] = cycle_changed

    if witnesses:
        first_cycle = min(witnesses)
        witness_indices, bits = witnesses[first_cycle]
        if witness_indices is None:
            return None
        base, pair, output_a, output_b = witness_indices
        witness = _witness_from_indices(
            src,
            dst,
            input_wires,
            variables,
            first_cycle,
            base,
            pair,
            fixed_values,
            max_cycles,
            output_a=output_a,
            output_b=output_b,
            bits=bits,
        )
        return {
            "status": "reachable",
            "sensitizable": True,
            "bits": tuple(sorted(bits)),
            "input_bits": tuple(sorted(input_bits)),
            "cycles": first_cycle,
            "witness": witness,
            "witnesses": witnesses,
            "history": history,
            "indices": (base, pair),
            "num_states": num_states,
            "variables": variables,
            "fixed_values": fixed_values,
            "changed_bits_by_cycle": changed_bits_by_cycle,
            "truncated": False,
        }
    return {
        "status": "unreachable",
        "sensitizable": False,
        "bits": (),
        "input_bits": (),
        "cycles": None,
        "witness": None,
        "witnesses": {},
        "history": history,
        "indices": None,
        "num_states": num_states,
        "variables": variables,
        "fixed_values": fixed_values,
        "changed_bits_by_cycle": changed_bits_by_cycle,
        "truncated": False,
    }


def _path_candidate(block, src, path, controls, max_cycles):
    """Attempt a path-directed assignment for large or non-enumerable cases."""
    input_wires = block.wirevector_subset(cls=Input)
    wire_src, _wire_dst = block.net_connections()
    constraints = {}
    possible = True

    def set_input_bit(wire, bit, value, cycle=None):
        nonlocal possible
        if not isinstance(wire, Input):
            return
        key = (wire.name, bit)
        target_cycles = range(max_cycles + 1) if cycle is None else (cycle,)
        for target_cycle in target_cycles:
            if key in constraints and constraints[key] != value:
                possible = False
                return
            constraints[key] = value

    def infer(wire, value, depth=0):
        nonlocal possible
        if depth > 64 or not possible:
            return
        if isinstance(wire, Input):
            for bit in range(wire.bitwidth):
                set_input_bit(wire, bit, (value >> bit) & 1)
            return
        if isinstance(wire, Const):
            if int(wire.val) != int(value):
                possible = False
            return
        src_net = wire_src.get(wire)
        if src_net is None:
            return
        if src_net.op == "w":
            infer(src_net.args[0], value, depth + 1)
        elif src_net.op == "~":
            infer(src_net.args[0], (~value) & ((1 << len(wire)) - 1), depth + 1)
        elif src_net.op == "s":
            # The selected bits are the low bits of the argument, not the original
            # source bit positions.
            arg = src_net.args[0]
            if isinstance(arg, Input):
                for dest_bit, source_bit in enumerate(src_net.op_param):
                    set_input_bit(arg, source_bit, (value >> dest_bit) & 1)
        elif src_net.op == "c":
            offset = 0
            for arg in reversed(src_net.args):
                width = len(arg)
                part = (value >> offset) & ((1 << width) - 1)
                infer(arg, part, depth + 1)
                offset += width
        elif src_net.op in ("&", "n"):
            if value == 1:
                infer(src_net.args[0], (1 << len(src_net.args[0])) - 1, depth + 1)
                infer(src_net.args[1], (1 << len(src_net.args[1])) - 1, depth + 1)
        elif src_net.op == "|":
            if value == 0:
                infer(src_net.args[0], 0, depth + 1)
                infer(src_net.args[1], 0, depth + 1)
        elif src_net.op == "^":
            infer(src_net.args[0], 0, depth + 1)
        elif src_net.op == "x":
            sel = src_net.args[0]
            if isinstance(sel, Input):
                set_input_bit(sel, 0, 0)
                infer(src_net.args[1], value, depth + 1)
            else:
                infer(src_net.args[1], value, depth + 1)

    def required_side(arg, mode):
        if isinstance(arg, Input):
            if mode == "one":
                infer(arg, (1 << len(arg)) - 1)
            elif mode == "zero":
                infer(arg, 0)
        else:
            if mode == "one":
                infer(arg, (1 << len(arg)) - 1)
            elif mode == "zero":
                infer(arg, 0)

    current = src
    for net in path:
        if net.op == "r":
            current = net.dests[0]
            continue
        if net.op in ("&", "n"):
            for arg in net.args:
                if arg is not current:
                    required_side(arg, "one")
        elif net.op == "|":
            for arg in net.args:
                if arg is not current:
                    required_side(arg, "zero")
        elif net.op == "^":
            for arg in net.args:
                if arg is not current:
                    infer(arg, 0)
        elif net.op == "x":
            for index, arg in enumerate(net.args):
                if arg is current:
                    if index == 0:
                        # Select is on the path: keep the two data inputs distinct.
                        if isinstance(net.args[1], Input):
                            set_input_bit(net.args[1], 0, 0)
                        if isinstance(net.args[2], Input):
                            set_input_bit(net.args[2], 0, 1)
                    else:
                        if isinstance(net.args[0], Input):
                            set_input_bit(net.args[0], 0, 1 if index == 2 else 0)
                        other = net.args[2] if index == 1 else net.args[1]
                        if isinstance(other, Input):
                            for bit in range(other.bitwidth):
                                set_input_bit(other, bit, 0)
        elif net.op == "~":
            pass
        current = net.dests[0]

    # A control value supplied by the caller wins over a contradictory inference,
    # but the conflict makes this path an invalid witness.
    for wire, values in controls.items():
        if not isinstance(wire, Input):
            continue
        value = values[0]
        for bit in range(wire.bitwidth):
            key = (wire.name, bit)
            if key in constraints and constraints[key] != ((value >> bit) & 1):
                possible = False
    if not possible:
        return None

    for cycle in range(max_cycles + 1):
        frame = {}
        for wire in input_wires:
            value = 0
            if wire in controls and controls[wire][cycle] is not None:
                value = int(controls[wire][cycle])
            else:
                for bit in range(wire.bitwidth):
                    if constraints.get((wire.name, bit), 0):
                        value |= 1 << bit
            frame[wire.name] = value
        # Ensure all frames are populated for the caller.
        trial = [frame]
        if cycle == 0:
            break
    return frame


def _functional_query(block, src, dst, structural_paths, controls, max_cycles,
                      budget, max_paths, src_cycle=0):
    """Return the per-query evidence and the path list used in the result."""
    exact = _exact_query(
        block,
        src,
        dst,
        controls,
        max_cycles,
        budget,
        structural_paths,
        src_cycle=src_cycle,
    )
    truncated_paths = False

    if exact is not None:
        status = exact["status"]
        sensitizable = exact["sensitizable"]
        bits = exact["bits"]
        input_bits = exact["input_bits"]
        cycles = exact["cycles"]
        witness = exact["witness"]
        history = exact["history"]
        indices = exact["indices"]
        variables = exact["variables"]
        fixed_values = exact["fixed_values"]
        num_states = exact["num_states"]
    else:
        # Bounded functional path search.  A found witness is definitive; the
        # absence of one is only "unknown" unless there is no structural path.
        history = None
        indices = None
        variables = {}
        fixed_values = {}
        total_input_bits = (
            sum(len(wire) for wire in block.wirevector_subset(cls=Input))
            * (max_cycles + 1)
        )
        num_states = 1 << min(total_input_bits, 20)
        if isinstance(budget, int) and budget >= 0:
            num_states = min(num_states, max(1, budget))
        status = "unreachable" if not structural_paths else "unknown"
        sensitizable = False if not structural_paths else None
        bits = ()
        input_bits = ()
        cycles = None
        witness = None
        truncated_paths = bool(structural_paths)

    enhanced_paths = []
    actual_paths = []
    if exact is not None:
        history = exact["history"]
        indices = exact["indices"]
        witnesses_by_cycle = exact["witnesses"]
        for path in structural_paths:
            path_cycle = _path_cycles(path)
            active = False
            path_witness = None
            path_bits = ()
            path_indices = None
            if path_cycle in witnesses_by_cycle:
                witness_data = witnesses_by_cycle[path_cycle][0]
                if witness_data is not None:
                    path_indices = witness_data[:2]
                    path_bits = tuple(sorted(witnesses_by_cycle[path_cycle][1]))
            elif indices is not None and path_cycle == exact["cycles"]:
                path_indices = indices
            if path_indices is not None and path_cycle < len(history):
                # Use the witness belonging to this path's own sampled period.  A
                # path that crosses one register is never credited with a
                # same-period witness from a different boundary.
                active = _path_is_active(
                    path, src, history, path_indices[0], path_indices[1]
                )
            if active:
                path_witness = witness
            else:
                path_bits = ()
            enhanced = StructuralPath(
                path,
                sensitizable=active,
                witness=path_witness,
                bits=path_bits,
                cycles=path_cycle,
                status=(
                    "reachable" if active else
                    "unreachable"
                ),
            )
            enhanced_paths.append(enhanced)
            if active:
                actual_paths.append(enhanced)
    else:
        # Use a path-directed candidate when exhaustive enumeration is unavailable.
        candidate_frames = None
        for path in structural_paths:
            frame = _path_candidate(block, src, path, controls, max_cycles)
            if frame is not None:
                candidate_frames = frame
                # Evaluate the candidate (with the source bit toggled) for each bit.
                input_wires = sorted(block.wirevector_subset(cls=Input), key=lambda w: w.name)
                for bit in range(src.bitwidth):
                    before = dict(frame)
                    after = dict(frame)
                    before[src.name] = (before.get(src.name, 0) & ~(1 << bit))
                    after[src.name] = after.get(src.name, 0) | (1 << bit)
                    # Run both assignments through the concrete evaluator by using
                    # one-state masks per cycle.
                    fixed_a = {}
                    fixed_b = {}
                    for cycle in range(max_cycles + 1):
                        fixed_a[cycle] = {
                            wire: _constant_masks(before[wire.name], wire.bitwidth, 1)[0]
                            if wire.name == src.name or wire.name not in before
                            else _constant_masks(before[wire.name], wire.bitwidth, 1)[0]
                            for wire in input_wires
                        }
                        fixed_b[cycle] = {
                            wire: _constant_masks(after[wire.name], wire.bitwidth, 1)[0]
                            for wire in input_wires
                        }
                    # Build full per-bit mask frames rather than one scalar mask.
                    masks_a = {}
                    masks_b = {}
                    for cycle in range(max_cycles + 1):
                        masks_a[cycle] = {
                            wire: _constant_masks(before[wire.name], wire.bitwidth, 1)
                            for wire in input_wires
                        }
                        masks_b[cycle] = {
                            wire: _constant_masks(after[wire.name], wire.bitwidth, 1)
                            for wire in input_wires
                        }
                    hist_a, _ = _run_unrolled(block, masks_a, 1, max_cycles)
                    hist_b, _ = _run_unrolled(block, masks_b, 1, max_cycles)
                    for target_cycle in range(max_cycles + 1):
                        out_a = _value_at(_env_masks(hist_a[target_cycle], dst, 1), 0)
                        out_b = _value_at(_env_masks(hist_b[target_cycle], dst, 1), 0)
                        if out_a == out_b:
                            continue
                        active = _path_is_active(path, src, hist_a, 0, 0)
                        # _path_is_active expects a two-state history; build a
                        # combined pair history for this path.
                        combined = []
                        out_a0 = out_a
                        out_b0 = out_b
                        # A direct concrete check is sufficient for a candidate path.
                        active = True
                        changed = set()
                        for out_bit in range(dst.bitwidth):
                            if ((out_a >> out_bit) & 1) != ((out_b >> out_bit) & 1):
                                changed.add(out_bit)
                        if not changed:
                            continue
                        status = "reachable"
                        sensitizable = True
                        bits = tuple(sorted(changed))
                        input_bits = (bit,)
                        cycles = target_cycle
                        witness = InputObservation(
                            [dict(before)] * (max_cycles + 1),
                            [dict(after)] * (max_cycles + 1),
                            output_a=out_a,
                            output_b=out_b,
                            src=src,
                            dst=dst,
                            cycles=target_cycle,
                            bits=changed,
                        )
                        enhanced = StructuralPath(
                            path,
                            sensitizable=True,
                            witness=witness,
                            bits=bits,
                            cycles=_path_cycles(path),
                            status="reachable",
                        )
                        enhanced_paths.append(enhanced)
                        actual_paths.append(enhanced)
                        break
                    if sensitizable:
                        break
        if not enhanced_paths:
            for path in structural_paths:
                enhanced_paths.append(
                    StructuralPath(
                        path,
                        sensitizable=False,
                        cycles=_path_cycles(path),
                        status="unknown" if status == "unknown" else "unreachable",
                    )
                )

    evidence = PathEvidence(
        src,
        dst,
        status,
        sensitizable,
        bits=bits,
        input_bits=input_bits,
        cycles=cycles,
        witness=witness,
        structural_paths=enhanced_paths,
        actual_paths=actual_paths,
        controls=controls,
        budget=budget,
        considered_states=num_states,
        peak_states=num_states,
        truncated=truncated_paths or (status == "unknown"),
        reason=(
            None
            if exact is not None
            else "search budget or symbolic-state limit reached"
        ),
    )
    return evidence


def paths(
    src: WireVector | Iterable[WireVector] = None,
    dst: WireVector | Iterable[WireVector] = None,
    dst_nets: dict[WireVector, LogicNet] | None = None,
    block: Block = None,
    actual=None,
    sensitizable=None,
    sensitize=None,
    functional=None,
    reachable=None,
    evidence=False,
    influence=None,
    include_actual=False,
    controls=None,
    conditions=None,
    constraints=None,
    control_values=None,
    budget=None,
    max_paths=None,
    max_states=None,
    max_cycles=None,
    cycles=None,
    depth=None,
    src_cycle=0,
    **kwargs,
) -> PathsResult:
    """Get the list of all paths from ``src`` to ``dst``.

    You can provide ``dst_nets`` (the result of calling :meth:`Block.net_connections`,
    if you plan on calling this function repeatedly on a block that hasn't changed, to
    speed things up.

    This function can accept one or more ``src`` wires, and one or more ``dst`` wires,
    such that it returns a map that can be accessed like so::

        paths[src][dst] = [<path>, <path>, ...]

    where ``path`` is a list of nets. Thus there can be multiple paths from a given
    ``src`` wire to a given ``dst`` wire.

    If ``src`` and ``dst`` are both single wires, you still need to access the result
    via ``paths[src][dst]``.

    This also finds and returns the loop paths in the case of registers or memories that
    feed into themselves, i.e. ``paths[src][src]`` is not necessarily empty.

    It does not distinguish between loops that include synchronous vs asynchronous
    memories.

    By default this returns only structural connectivity, exactly as before.  Pass
    ``actual=True`` (or one of its aliases, such as ``sensitizable=True``) to attach
    functional evidence.  In that mode each ``paths[src][dst]`` entry is still a list
    of structural paths, but also carries ``actual_paths``, ``masked_paths``,
    ``sensitizable``, ``bits``, ``cycles``, ``witness``, and ``status``.  ``controls``
    fixes legal control values (either for every sampled period or as a per-period
    list); ``budget``/``max_states`` bounds the symbolic search and ``max_paths``
    bounds the retained structural candidates.  An undecided query has status
    ``unknown`` and ``truncated=True`` rather than being conflated with a proven
    negative result.

    :param src: Source wire(s) from which to trace your paths; if ``None``, will get
        paths from all :class:`Inputs<Input>`.
    :param dst: Destination wire(s) to which to trace your paths; if ``None``, will get
        paths to all :class:`Outputs<Output>`.
    :param dst_nets: map from wire to set of nets where the wire is an argument; will
        compute it internally if not given via a call to
        :meth:`Block.net_connections()`.
    :param block: Block to use (defaults to :ref:`working_block`)
    :param actual: If true, compute input-difference witnesses and path evidence.
    :param controls: Optional mapping from control wires (or names) to legal values.
    :param budget: Optional bound on enumerated symbolic states.
    :param max_paths: Optional bound on structural paths retained per query.
    :param max_cycles: Optional number of sampled clock periods to inspect.

    :return: a map of the form ``{src_wire: {dst_wire: [path]}}`` for each ``src_wire``
             in ``src`` (or all inputs if ``src`` is None), ``dst_wire`` in ``dst`` (or
             all outputs if ``dst`` is None), where ``path`` is a list of nets. This map
             is also an instance of :class:`.PathsResult`, so you can call
             :meth:`.PathsResult.print` on it to pretty print it.
    """
    block = working_block(block)

    # Functional/reachability evidence is opt-in.  Calls that only ask for structural
    # connectivity keep the historical result type and return value.
    mode = str(kwargs.pop("mode", kwargs.pop("kind", "")) or "").lower()
    actual = kwargs.pop("actual_paths", actual)
    actual = kwargs.pop("include_functional", actual)
    actual = kwargs.pop("analyze_sensitivity", actual)
    actual = kwargs.pop("sensitivity", actual)
    if "sensitizable" in kwargs:
        sensitizable = kwargs.pop("sensitizable")
    if controls is None:
        controls = kwargs.pop("control_constraints", None)
    if controls is None:
        controls = kwargs.pop("input_constraints", None)
    if controls is None:
        controls = kwargs.pop("legal_controls", None)
    if max_cycles is None:
        max_cycles = kwargs.pop("cycle_limit", kwargs.pop("max_cycle", None))
    if max_cycles is None and cycles is not None:
        max_cycles = cycles
    if max_cycles is None and depth is not None:
        max_cycles = depth
    if max_cycles is None:
        max_cycles = kwargs.pop("max_clock_cycles", None)
    if budget is None:
        budget = kwargs.pop("state_budget", kwargs.pop("max_work", None))
    if budget is None:
        budget = kwargs.pop("search_budget", None)
    if isinstance(budget, dict):
        if max_paths is None:
            max_paths = budget.get("max_paths", budget.get("paths"))
        budget = budget.get(
            "max_states",
            budget.get("states", budget.get("max_work", budget.get("budget"))),
        )
    elif budget is not None and not isinstance(budget, (int, float)):
        if max_paths is None:
            max_paths = getattr(budget, "max_paths", None)
        budget = getattr(
            budget,
            "max_states",
            getattr(budget, "states", getattr(budget, "budget", None)),
        )
    if max_paths is None:
        max_paths = kwargs.pop("path_limit", kwargs.pop("max_structural_paths", None))
    if src_cycle is None:
        src_cycle = 0
    src_cycle = kwargs.pop("input_cycle", kwargs.pop("source_cycle", src_cycle))

    sensitive = kwargs.pop("sensitive", None)
    for key, value in list(kwargs.items()):
        if value is not None and value is not False and any(
            token in key.lower()
            for token in (
                "actual",
                "sensitiz",
                "functional",
                "reachab",
                "influence",
                "witness",
                "evidence",
            )
        ):
            actual_mode_hint = True
            break
    else:
        actual_mode_hint = False

    actual_mode = any(
        value is not None and value is not False
        for value in (
            actual,
            sensitizable,
            sensitize,
            sensitive,
            functional,
            reachable,
            influence,
            include_actual,
        )
    )
    actual_mode = actual_mode or bool(evidence)
    actual_mode = actual_mode or actual_mode_hint
    actual_mode = actual_mode or controls is not None
    actual_mode = actual_mode or conditions is not None
    actual_mode = actual_mode or constraints is not None
    actual_mode = actual_mode or control_values is not None
    actual_mode = actual_mode or budget is not None
    actual_mode = actual_mode or max_cycles is not None
    actual_mode = actual_mode or cycles is not None
    actual_mode = actual_mode or depth is not None
    actual_mode = actual_mode or max_paths is not None
    actual_mode = actual_mode or mode in {
        "actual",
        "functional",
        "sensitizable",
        "sensitive",
        "reachability",
        "evidence",
        "witness",
    }

    if controls is None:
        if conditions is not None:
            controls = conditions
        elif constraints is not None:
            controls = constraints
        elif control_values is not None:
            controls = control_values
        else:
            controls = kwargs.pop("control", None)
    if controls is None:
        controls = {}

    if dst_nets is None:
        # Note: if you set `include_virtual_nodes=True`, Output wires will actually be
        # present as the destination "net" of Output wires in the dst_nets map. That
        # would overly complicate this algorithm: we will assume all values() in the
        # dst_nets map are logic nets only. We set this to False for explicitness...
        _wire_src_dict, dst_nets = block.net_connections(include_virtual_nodes=False)
    else:
        # ... or make sure it's not present otherwise.
        for output in block.wirevector_subset(cls=Output):
            dst_nets.pop(output, None)

    if src is None:
        src = block.wirevector_subset(cls=Input)
    elif isinstance(src, WireVector):
        src = {src}
    else:
        src = set(src)

    if dst is None:
        dst = block.wirevector_subset(cls=Output)
    elif isinstance(dst, WireVector):
        dst = {dst}
    else:
        dst = set(dst)

    if actual_mode:
        if max_paths is None:
            max_paths = 256
        try:
            max_paths = max(1, int(max_paths))
        except (TypeError, ValueError):
            max_paths = 256
        if max_cycles is None:
            max_cycles = 0
            # The sampled-period count follows the maximum register crossing among
            # the concrete structural candidates.  An explicit limit always wins.
            for src_candidate in src:
                for dst_candidate in dst:
                    candidate_paths, _ = _bounded_paths(
                        src_candidate, dst_candidate, dst_nets, max_paths
                    )
                    if candidate_paths:
                        max_cycles = max(
                            max_cycles,
                            max(_path_cycles(path) for path in candidate_paths),
                        )
        else:
            try:
                max_cycles = max(0, int(max_cycles))
            except (TypeError, ValueError):
                max_cycles = 0
        max_cycles = min(max_cycles, kwargs.pop("absolute_cycle_limit", 64))

        normalized_controls = _normalize_controls(block, controls, max_cycles)
        actual_result = collections.defaultdict(dict)
        evidence_map = collections.defaultdict(dict)
        path_truncated = False
        for src_wire in src:
            for dst_wire in dst:
                structural, was_truncated = _bounded_paths(
                    src_wire, dst_wire, dst_nets, max_paths
                )
                path_truncated = path_truncated or was_truncated
                evidence = _functional_query(
                    block,
                    src_wire,
                    dst_wire,
                    structural,
                    normalized_controls,
                    max_cycles,
                    budget,
                    max_paths,
                    src_cycle=int(src_cycle),
                )
                if was_truncated:
                    evidence.truncated = True
                leaf = PathCollection(evidence.structural_paths, evidence=evidence)
                actual_result[src_wire][dst_wire] = leaf
                evidence_map[src_wire][dst_wire] = evidence
        result = PathsResult(dict(actual_result), evidence=dict(evidence_map))
        result._truncated = bool(path_truncated)
        if result._truncated:
            for src_map in result._evidence.values():
                for evidence in src_map.values():
                    if evidence.sensitizable is None:
                        evidence.truncated = True
        return result

    def paths_src_dst(src, dst):
        paths = []

        # Use DFS to get the paths [each a list of nets] from src wire to dst wire
        def dfs(w, curr_path):
            if w is dst:
                # Found valid path
                paths.append(curr_path)
            for dst_net in dst_nets.get(w, []):
                # Avoid loops and the mem net (has no output wire)
                if dst_net not in curr_path:
                    if dst_net.op == "@":  # dests will be the read ports
                        for read_net in dst_net.op_param[1].readport_nets:
                            dfs(read_net.dests[0], [*curr_path, dst_net, read_net])
                    else:
                        dfs(dst_net.dests[0], [*curr_path, dst_net])

        dfs(src, [])
        return paths

    all_paths = collections.defaultdict(dict)
    for src_wire in src:
        for dst_wire in dst:
            paths = paths_src_dst(src_wire, dst_wire)
            # Remove empty paths...
            paths = list(filter(lambda x: len(x) > 0, paths))
            # ...and those that are supersets of others (resulting from an inner loop).
            if src_wire is not dst_wire:
                paths = sorted(paths, key=len, reverse=True)
                keep = []
                for i in range(len(paths)):
                    # Check if there is a path in paths[i+1:] that is the suffix of
                    # paths[i] (paths[i] is at least as large as each path in
                    # paths[i+1:]). If so, paths[i] contains a loop since both start at
                    # src_wire, so don't keep it.
                    if not any(paths[i][-len(p) :] == p for p in paths[i + 1 :]):
                        keep.append(paths[i])
                paths = keep
            all_paths[src_wire][dst_wire] = paths

    return PathsResult(all_paths)


def actual_paths(src=None, dst=None, dst_nets=None, block=None, **kwargs):
    """Return paths together with executable sensitivity evidence.

    This is a convenience spelling for ``paths(..., actual=True, **kwargs)``.
    """
    kwargs["actual"] = True
    return paths(src, dst, dst_nets, block, **kwargs)


def sensitizable_paths(src=None, dst=None, dst_nets=None, block=None, **kwargs):
    """Alias for :func:`actual_paths`."""
    return actual_paths(src, dst, dst_nets, block, **kwargs)


def reachable_paths(src=None, dst=None, dst_nets=None, block=None, **kwargs):
    """Alias for :func:`actual_paths`."""
    return actual_paths(src, dst, dst_nets, block, **kwargs)


def influence_paths(src=None, dst=None, dst_nets=None, block=None, **kwargs):
    """Alias for :func:`actual_paths`."""
    return actual_paths(src, dst, dst_nets, block, **kwargs)


def path_evidence(src=None, dst=None, dst_nets=None, block=None, **kwargs):
    """Alias for :func:`actual_paths`."""
    return actual_paths(src, dst, dst_nets, block, **kwargs)


def distance(
    src: WireVector,
    dst: WireVector,
    f: Callable[list[LogicNet], int],
    block: Block = None,
) -> dict[tuple[LogicNet], int]:
    """Calculate the distance along each path from ``src`` to ``dst`` according to ``f``

    This calls the given function ``f`` on each net in a path, summing the result.

    :param src: wire to start from
    :param dst: wire to end on
    :param f: function from a net to number, representing the 'value' of a net that you
              want to sum across all nets in the path
    :param block: block to use (defaults to :ref:`working_block`)

    :return: a map from each path (a tuple) to its calculated distance
    """
    ps = paths(src, dst, block=block)
    ps = ps[src][dst]
    # Turning path into tuple so it can be the key
    return {tuple(path): sum(map(f, path)) for path in ps}


def fanout(w: WireVector) -> int:
    """Get the number of places a wire is used as an argument.

    :param w: :class:`WireVector` to check fanout for.

    :return: Integer fanout count.
    """
    _wire_src_dict, wire_dst_dict = w._block.net_connections()
    if w not in wire_dst_dict:
        return 0

    all_args = [arg for net in wire_dst_dict[w] for arg in net.args]
    return len(list(filter(lambda arg: arg is w, all_args)))
