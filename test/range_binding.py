"""Two independently bound range-processing channels.

The design is intentionally written as a GateForge module: Python configuration
creates two separate channels with different valid-bit windows and numeric
clip bounds.  Each channel keeps its own response metadata and active status
table, so equal displayed values from different bit positions never share a
result or a clipping state.
"""

from dataclasses import dataclass
import sys

from gateforge.compiler import CompileModule
from gateforge.core import RenderOptions
from gateforge.dsl import _else, _if, always, const, cond, reg, wire


DATA_WIDTH = 16
POSITION_WIDTH = 4
WIDTH_WIDTH = 4
FIELD_WIDTH = 8
BOUND_WIDTH = 8
STATUS_WIDTH = 3
CLIP_WIDTH = 3
ACTIVE_ENTRIES = 8
DIAG_SLOT = ACTIVE_ENTRIES
TABLE_DEPTH = ACTIVE_ENTRIES + 1
ADDRESS_WIDTH = (TABLE_DEPTH - 1).bit_length()
MAIN_ADDRESS_WIDTH = (ACTIVE_ENTRIES - 1).bit_length()
COUNT_WIDTH = ACTIVE_ENTRIES.bit_length()
CONFIG_SWITCH_CYCLES = 2

STATUS_UNALLOCATED = 0
STATUS_NULL = 1
STATUS_PENDING = 2
STATUS_CONFIRMED = 3
STATUS_CONFIG_ERROR = 4

CLIP_OK = 0
CLIP_LOW = 1
CLIP_HIGH = 2
CLIP_NULL = 3


@dataclass(frozen=True)
class RangeChannelConfig:
    prefix: str
    bit_low: int
    bit_width: int
    value_min: int
    value_max: int


DEFAULT_CONFIG_A = RangeChannelConfig("a", bit_low=0, bit_width=4,
                                      value_min=0, value_max=10)
DEFAULT_CONFIG_B = RangeChannelConfig("b", bit_low=5, bit_width=6,
                                      value_min=0, value_max=42)


def _input_port(name: str, width: int = 1):
    return wire(name, width).input.port


def _output_wire_port(name: str, width: int = 1):
    return wire(name, width).output.port


def _output_reg_port(name: str, width: int = 1):
    return reg(name, width).output.port


def declare_channel_ports(prefix: str) -> dict:
    inputs = {
        "pause": _input_port(f"{prefix}_pause"),
        "cfg_commit": _input_port(f"{prefix}_cfg_commit"),
        "cfg_lo": _input_port(f"{prefix}_cfg_lo", POSITION_WIDTH),
        "cfg_width": _input_port(f"{prefix}_cfg_width", WIDTH_WIDTH),
        "cfg_min": _input_port(f"{prefix}_cfg_min", BOUND_WIDTH),
        "cfg_max": _input_port(f"{prefix}_cfg_max", BOUND_WIDTH),
        "req_valid": _input_port(f"{prefix}_req_valid"),
        "req_data": _input_port(f"{prefix}_req_data", DATA_WIDTH),
        "req_null": _input_port(f"{prefix}_req_null"),
        "diag_start": _input_port(f"{prefix}_diag_start"),
        "diag_data": _input_port(f"{prefix}_diag_data", DATA_WIDTH),
        "diag_confirm": _input_port(f"{prefix}_diag_confirm"),
        "entry_addr": _input_port(f"{prefix}_entry_addr", ADDRESS_WIDTH),
    }
    output_wires = {
        "req_ready": _output_wire_port(f"{prefix}_req_ready"),
        "cfg_busy": _output_wire_port(f"{prefix}_cfg_busy"),
        "entry_status": _output_wire_port(f"{prefix}_entry_status", STATUS_WIDTH),
        "entry_value": _output_wire_port(f"{prefix}_entry_value", FIELD_WIDTH),
        "entry_lo": _output_wire_port(f"{prefix}_entry_lo", POSITION_WIDTH),
        "entry_width": _output_wire_port(f"{prefix}_entry_width", WIDTH_WIDTH),
        "entry_clip": _output_wire_port(f"{prefix}_entry_clip", CLIP_WIDTH),
    }
    output_regs = {
        "cfg_error": _output_reg_port(f"{prefix}_cfg_error"),
        "rsp_valid": _output_reg_port(f"{prefix}_rsp_valid"),
        "rsp_data": _output_reg_port(f"{prefix}_rsp_data", FIELD_WIDTH),
        "rsp_raw": _output_reg_port(f"{prefix}_rsp_raw", FIELD_WIDTH),
        "rsp_lo": _output_reg_port(f"{prefix}_rsp_lo", POSITION_WIDTH),
        "rsp_width": _output_reg_port(f"{prefix}_rsp_width", WIDTH_WIDTH),
        "rsp_status": _output_reg_port(f"{prefix}_rsp_status", STATUS_WIDTH),
        "rsp_clip": _output_reg_port(f"{prefix}_rsp_clip", CLIP_WIDTH),
        "state": _output_reg_port(f"{prefix}_state", STATUS_WIDTH),
        "clip_code": _output_reg_port(f"{prefix}_clip_code", CLIP_WIDTH),
        "active_count": _output_reg_port(f"{prefix}_active_count", COUNT_WIDTH),
        "diag_state": _output_reg_port(f"{prefix}_diag_state", STATUS_WIDTH),
        "diag_busy": _output_reg_port(f"{prefix}_diag_busy"),
        "diag_value": _output_reg_port(f"{prefix}_diag_value", FIELD_WIDTH),
        "diag_clip": _output_reg_port(f"{prefix}_diag_clip", CLIP_WIDTH),
        "diag_lo": _output_reg_port(f"{prefix}_diag_lo", POSITION_WIDTH),
        "diag_width": _output_reg_port(f"{prefix}_diag_width", WIDTH_WIDTH),
    }
    return {**inputs, **output_wires, **output_regs}


def _field_mask(width_expr):
    return (const(1, FIELD_WIDTH).sll(width_expr) - const(1, FIELD_WIDTH))


def _clamp_value(value_expr, min_expr, max_expr):
    return cond(
        value_expr < min_expr,
        min_expr,
        cond(value_expr > max_expr, max_expr, value_expr),
    )


def _clip_code(value_expr, min_expr, max_expr):
    return cond(
        value_expr < min_expr,
        const(CLIP_LOW, CLIP_WIDTH),
        cond(value_expr > max_expr,
            const(CLIP_HIGH, CLIP_WIDTH),
            const(CLIP_OK, CLIP_WIDTH)),
    )


def build_channel(config: RangeChannelConfig, clk, rst, ports: dict) -> None:
    prefix = config.prefix

    cfg_lo = reg(f"{prefix}_cfg_lo_r", POSITION_WIDTH)
    cfg_width = reg(f"{prefix}_cfg_width_r", WIDTH_WIDTH)
    cfg_min = reg(f"{prefix}_cfg_min_r", BOUND_WIDTH)
    cfg_max = reg(f"{prefix}_cfg_max_r", BOUND_WIDTH)
    cfg_wait = reg(f"{prefix}_cfg_wait_r", WIDTH_WIDTH)
    alloc_ptr = reg(f"{prefix}_alloc_ptr_r", MAIN_ADDRESS_WIDTH)
    alloc_index = const(0, 1) % alloc_ptr

    entry_status_mem = reg(f"{prefix}_entry_status_mem", STATUS_WIDTH).array(TABLE_DEPTH)
    entry_value_mem = reg(f"{prefix}_entry_value_mem", FIELD_WIDTH).array(TABLE_DEPTH)
    entry_lo_mem = reg(f"{prefix}_entry_lo_mem", POSITION_WIDTH).array(TABLE_DEPTH)
    entry_width_mem = reg(f"{prefix}_entry_width_mem", WIDTH_WIDTH).array(TABLE_DEPTH)
    entry_clip_mem = reg(f"{prefix}_entry_clip_mem", CLIP_WIDTH).array(TABLE_DEPTH)

    cfg_input_ok = wire(f"{prefix}_cfg_input_ok")
    span = (const(0, 1) % ports["cfg_lo"]) + (const(0, 1) % ports["cfg_width"])
    cfg_input_ok <<= (
        (ports["cfg_width"] != const(0, WIDTH_WIDTH))
        & (ports["cfg_width"] <= const(FIELD_WIDTH, WIDTH_WIDTH))
        & (span <= const(DATA_WIDTH, POSITION_WIDTH + 1))
        & (ports["cfg_min"] <= ports["cfg_max"])
    )

    shifted_request = wire(f"{prefix}_shifted_request", DATA_WIDTH)
    shifted_request <<= ports["req_data"].srl(cfg_lo)
    request_field = wire(f"{prefix}_request_field", FIELD_WIDTH)
    request_field <<= shifted_request[FIELD_WIDTH - 1:0] & _field_mask(cfg_width)
    request_clipped = wire(f"{prefix}_request_clipped", FIELD_WIDTH)
    request_clip = wire(f"{prefix}_request_clip", CLIP_WIDTH)
    request_clipped <<= _clamp_value(request_field, cfg_min, cfg_max)
    request_clip <<= _clip_code(request_field, cfg_min, cfg_max)

    shifted_diagnostic = wire(f"{prefix}_shifted_diagnostic", DATA_WIDTH)
    shifted_diagnostic <<= ports["diag_data"].srl(cfg_lo)
    diagnostic_field = wire(f"{prefix}_diagnostic_field", FIELD_WIDTH)
    diagnostic_field <<= shifted_diagnostic[FIELD_WIDTH - 1:0] & _field_mask(cfg_width)
    diagnostic_clipped = wire(f"{prefix}_diagnostic_clipped", FIELD_WIDTH)
    diagnostic_clip = wire(f"{prefix}_diagnostic_clip", CLIP_WIDTH)
    diagnostic_clipped <<= _clamp_value(diagnostic_field, cfg_min, cfg_max)
    diagnostic_clip <<= _clip_code(diagnostic_field, cfg_min, cfg_max)

    ready_expr = (
        (~ports["pause"])
        & (cfg_wait == const(0, WIDTH_WIDTH))
        & (~ports["cfg_commit"])
    )
    ports["req_ready"] <<= ready_expr
    ports["cfg_busy"] <<= cfg_wait != const(0, WIDTH_WIDTH)

    ports["entry_status"] <<= entry_status_mem[ports["entry_addr"]]
    ports["entry_value"] <<= entry_value_mem[ports["entry_addr"]]
    ports["entry_lo"] <<= entry_lo_mem[ports["entry_addr"]]
    ports["entry_width"] <<= entry_width_mem[ports["entry_addr"]]
    ports["entry_clip"] <<= entry_clip_mem[ports["entry_addr"]]

    with always(clk.posedge):
        with _if(rst == const(1, 1)):
            cfg_lo <<= const(config.bit_low, POSITION_WIDTH)
            cfg_width <<= const(config.bit_width, WIDTH_WIDTH)
            cfg_min <<= const(config.value_min, BOUND_WIDTH)
            cfg_max <<= const(config.value_max, BOUND_WIDTH)
            cfg_wait <<= const(0, WIDTH_WIDTH)
            alloc_ptr <<= const(0, MAIN_ADDRESS_WIDTH)
            ports["active_count"] <<= const(0, COUNT_WIDTH)
            ports["cfg_error"] <<= const(0, 1)
            ports["rsp_valid"] <<= const(0, 1)
            ports["rsp_data"] <<= const(0, FIELD_WIDTH)
            ports["rsp_raw"] <<= const(0, FIELD_WIDTH)
            ports["rsp_lo"] <<= const(0, POSITION_WIDTH)
            ports["rsp_width"] <<= const(0, WIDTH_WIDTH)
            ports["rsp_status"] <<= const(STATUS_UNALLOCATED, STATUS_WIDTH)
            ports["rsp_clip"] <<= const(CLIP_OK, CLIP_WIDTH)
            ports["state"] <<= const(STATUS_UNALLOCATED, STATUS_WIDTH)
            ports["clip_code"] <<= const(CLIP_OK, CLIP_WIDTH)
            ports["diag_state"] <<= const(STATUS_UNALLOCATED, STATUS_WIDTH)
            ports["diag_busy"] <<= const(0, 1)
            ports["diag_value"] <<= const(0, FIELD_WIDTH)
            ports["diag_clip"] <<= const(CLIP_OK, CLIP_WIDTH)
            ports["diag_lo"] <<= const(0, POSITION_WIDTH)
            ports["diag_width"] <<= const(0, WIDTH_WIDTH)

            for slot in range(TABLE_DEPTH):
                entry_status_mem[slot] <<= const(STATUS_UNALLOCATED, STATUS_WIDTH)
                entry_value_mem[slot] <<= const(0, FIELD_WIDTH)
                entry_lo_mem[slot] <<= const(0, POSITION_WIDTH)
                entry_width_mem[slot] <<= const(0, WIDTH_WIDTH)
                entry_clip_mem[slot] <<= const(CLIP_OK, CLIP_WIDTH)

        with _else():
            with _if(cfg_wait != const(0, WIDTH_WIDTH)):
                cfg_wait <<= cfg_wait - const(1, WIDTH_WIDTH)

            with _if(ports["cfg_commit"]):
                with _if(cfg_input_ok == const(1, 1)):
                    cfg_lo <<= ports["cfg_lo"]
                    cfg_width <<= ports["cfg_width"]
                    cfg_min <<= ports["cfg_min"]
                    cfg_max <<= ports["cfg_max"]
                    cfg_wait <<= const(CONFIG_SWITCH_CYCLES, WIDTH_WIDTH)
                    ports["cfg_error"] <<= const(0, 1)
                with _else():
                    ports["cfg_error"] <<= const(1, 1)
                    ports["state"] <<= const(STATUS_CONFIG_ERROR, STATUS_WIDTH)
                    ports["rsp_valid"] <<= const(0, 1)

            accept_request = (
                ports["req_valid"]
                & (~ports["pause"])
                & (cfg_wait == const(0, WIDTH_WIDTH))
                & (~ports["cfg_commit"])
            )
            with _if(accept_request):
                with _if(ports["req_null"] == const(1, 1)):
                    ports["state"] <<= const(STATUS_NULL, STATUS_WIDTH)
                    ports["clip_code"] <<= const(CLIP_NULL, CLIP_WIDTH)
                    ports["rsp_valid"] <<= const(1, 1)
                    ports["rsp_data"] <<= const(0, FIELD_WIDTH)
                    ports["rsp_raw"] <<= const(0, FIELD_WIDTH)
                    ports["rsp_lo"] <<= cfg_lo
                    ports["rsp_width"] <<= cfg_width
                    ports["rsp_status"] <<= const(STATUS_NULL, STATUS_WIDTH)
                    ports["rsp_clip"] <<= const(CLIP_NULL, CLIP_WIDTH)
                    entry_status_mem[alloc_index] <<= const(STATUS_NULL, STATUS_WIDTH)
                    entry_value_mem[alloc_index] <<= const(0, FIELD_WIDTH)
                    entry_lo_mem[alloc_index] <<= cfg_lo
                    entry_width_mem[alloc_index] <<= cfg_width
                    entry_clip_mem[alloc_index] <<= const(CLIP_NULL, CLIP_WIDTH)
                with _else():
                    ports["state"] <<= const(STATUS_CONFIRMED, STATUS_WIDTH)
                    ports["clip_code"] <<= request_clip
                    ports["rsp_valid"] <<= const(1, 1)
                    ports["rsp_data"] <<= request_clipped
                    ports["rsp_raw"] <<= request_field
                    ports["rsp_lo"] <<= cfg_lo
                    ports["rsp_width"] <<= cfg_width
                    ports["rsp_status"] <<= const(STATUS_CONFIRMED, STATUS_WIDTH)
                    ports["rsp_clip"] <<= request_clip
                    entry_status_mem[alloc_index] <<= const(STATUS_CONFIRMED, STATUS_WIDTH)
                    entry_value_mem[alloc_index] <<= request_clipped
                    entry_lo_mem[alloc_index] <<= cfg_lo
                    entry_width_mem[alloc_index] <<= cfg_width
                    entry_clip_mem[alloc_index] <<= request_clip

                alloc_ptr <<= alloc_ptr + const(1, MAIN_ADDRESS_WIDTH)
                with _if(ports["active_count"] < const(ACTIVE_ENTRIES, COUNT_WIDTH)):
                    ports["active_count"] <<= (
                        ports["active_count"] + const(1, COUNT_WIDTH)
                    )
            with _else():
                ports["rsp_valid"] <<= const(0, 1)

            with _if(ports["diag_start"] & (~ports["pause"])):
                ports["diag_state"] <<= const(STATUS_PENDING, STATUS_WIDTH)
                ports["diag_busy"] <<= const(1, 1)
                ports["diag_value"] <<= diagnostic_clipped
                ports["diag_clip"] <<= diagnostic_clip
                ports["diag_lo"] <<= cfg_lo
                ports["diag_width"] <<= cfg_width
                entry_status_mem[DIAG_SLOT] <<= const(STATUS_PENDING, STATUS_WIDTH)
                entry_value_mem[DIAG_SLOT] <<= diagnostic_clipped
                entry_lo_mem[DIAG_SLOT] <<= cfg_lo
                entry_width_mem[DIAG_SLOT] <<= cfg_width
                entry_clip_mem[DIAG_SLOT] <<= diagnostic_clip

            with _if(ports["diag_confirm"] & (~ports["pause"])):
                ports["diag_state"] <<= const(STATUS_CONFIRMED, STATUS_WIDTH)
                ports["diag_busy"] <<= const(0, 1)
                entry_status_mem[DIAG_SLOT] <<= const(STATUS_CONFIRMED, STATUS_WIDTH)


def RangeBindingTop(config_a: RangeChannelConfig = DEFAULT_CONFIG_A,
                    config_b: RangeChannelConfig = DEFAULT_CONFIG_B):
    clk = wire("CLK").input.port
    rst = wire("RST").input.port

    ports_a = declare_channel_ports(config_a.prefix)
    ports_b = declare_channel_ports(config_b.prefix)

    build_channel(config_a, clk, rst, ports_a)
    build_channel(config_b, clk, rst, ports_b)

    return {"clk": clk, "rst": rst, "a": ports_a, "b": ports_b}


def main() -> None:
    options = RenderOptions(indent="    ", prohibitUndeclaredNets=False)
    CompileModule(RangeBindingTop, sys.stdout, renderOptions=options,
                  moduleName="RangeBindingTop")


if __name__ == "__main__":
    main()
