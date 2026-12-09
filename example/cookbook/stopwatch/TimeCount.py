import myhdl
from myhdl import *

REPORT_IDLE = 0
REPORT_TICK = 1
REPORT_BACK = 2
REPORT_START = 3
REPORT_PAUSE = 4
REPORT_PRESET_OK = 5
REPORT_PRESET_INVALID = 6
REPORT_RESET = 7
REPORT_ADJUST_FORWARD = 8


def _bit_signal():
    return Signal(bool(0))


def _digit_signal():
    return Signal(intbv(0)[4:])


def _report_signal():
    return Signal(intbv(0)[8:])


def _precision_signal():
    return Signal(intbv(0)[2:])


def _first_port(*candidates):
    for candidate in candidates:
        if candidate is not None:
            return candidate
    return None


def AdjustableTimeCount(
    tens,
    ones,
    tenths,
    startstop,
    reset,
    clock,
    adjust=None,
    back=None,
    direction=None,
    preset_tens=None,
    preset_ones=None,
    preset_tenths=None,
    preset=None,
    preset_load=None,
    load=None,
    set_tens=None,
    set_ones=None,
    set_tenths=None,
    report=None,
    status=None,
    event=None,
    error=None,
    preset_error=None,
    preset_ack=None,
    preset_reject=None,
    tick_ack=None,
    back_ack=None,
    adjust_ack=None,
    start_ack=None,
    stop_ack=None,
    accepted=None,
    running=None,
    precision=None,
    precision_latched=None,
    **aliases,
):

    """Enhanced BCD stopwatch with backward adjustment and preset.

    The displayed range is ``00.0`` through ``59.9``.  Every clock edge
    performs at most one BCD step or one atomic parallel load.  Borrow and
    carry propagate through the digit registers in the same clock update.

    The optional names are compatibility aliases for the canonical ports.
    Omitted observation ports are connected to internal dummy signals so the
    synchronous generator has a fixed, conversion-friendly port set.
    """

    adjust_port = adjust if adjust is not None else back
    if adjust_port is None:
        adjust_port = aliases.get(
            "backward", aliases.get("decrement", aliases.get("down"))
        )
    if adjust_port is None:
        adjust_port = _bit_signal()

    direction_port = direction
    if direction_port is None:
        direction_port = aliases.get("direction", aliases.get("dir"))
    if direction_port is None:
        direction_port = _bit_signal()

    preset_tens_port = preset_tens
    if preset_tens_port is None:
        preset_tens_port = set_tens
    if preset_tens_port is None:
        preset_tens_port = aliases.get(
            "ptens", aliases.get("preset_tens_value")
        )
    if preset_tens_port is None:
        preset_tens_port = _digit_signal()

    preset_ones_port = preset_ones
    if preset_ones_port is None:
        preset_ones_port = set_ones
    if preset_ones_port is None:
        preset_ones_port = aliases.get(
            "pones", aliases.get("preset_ones_value")
        )
    if preset_ones_port is None:
        preset_ones_port = _digit_signal()

    preset_tenths_port = preset_tenths
    if preset_tenths_port is None:
        preset_tenths_port = set_tenths
    if preset_tenths_port is None:
        preset_tenths_port = aliases.get(
            "ptenths", aliases.get("preset_tenths_value")
        )
    if preset_tenths_port is None:
        preset_tenths_port = _digit_signal()

    preset_port = preset
    if preset_port is None:
        preset_port = preset_load
    if preset_port is None:
        preset_port = load
    if preset_port is None:
        preset_port = aliases.get(
            "preset_req", aliases.get("preset_valid", aliases.get("set"))
        )
    if preset_port is None:
        preset_port = _bit_signal()

    precision_port = precision
    if precision_port is None:
        precision_port = _precision_signal()

    report_port = report
    if report_port is None:
        report_port = status
    if report_port is None:
        report_port = event
    if report_port is None:
        report_port = aliases.get("report")
    if report_port is None:
        report_port = _report_signal()

    error_out = _first_port(
        error, aliases.get("invalid"), aliases.get("fault")
    )
    if error_out is None:
        error_out = _bit_signal()

    preset_error_out = _first_port(
        preset_error,
        aliases.get("preset_fault"),
        aliases.get("preset_invalid"),
    )
    if preset_error_out is None:
        preset_error_out = _bit_signal()

    preset_ack_out = _first_port(
        preset_ack, aliases.get("preset_accept"), aliases.get("load_ack")
    )
    if preset_ack_out is None:
        preset_ack_out = _bit_signal()

    preset_reject_out = _first_port(
        preset_reject,
        aliases.get("preset_nack"),
        aliases.get("preset_rejected"),
    )
    if preset_reject_out is None:
        preset_reject_out = _bit_signal()

    tick_ack_out = _first_port(tick_ack, aliases.get("tick_pulse"))
    if tick_ack_out is None:
        tick_ack_out = _bit_signal()

    back_ack_out = _first_port(back_ack, aliases.get("back_pulse"))
    if back_ack_out is None:
        back_ack_out = _bit_signal()

    adjust_ack_out = _first_port(
        adjust_ack, aliases.get("adjust_accepted"), aliases.get("step_ack")
    )
    if adjust_ack_out is None:
        adjust_ack_out = _bit_signal()

    start_ack_out = _first_port(
        start_ack, aliases.get("start_accepted"), aliases.get("resume_ack")
    )
    if start_ack_out is None:
        start_ack_out = _bit_signal()

    stop_ack_out = _first_port(
        stop_ack, aliases.get("stop_accepted"), aliases.get("pause_ack")
    )
    if stop_ack_out is None:
        stop_ack_out = _bit_signal()

    accepted_out = _first_port(
        accepted,
        aliases.get("accept"),
        aliases.get("ack"),
        aliases.get("ready"),
    )
    if accepted_out is None:
        accepted_out = _bit_signal()

    running_out = _first_port(
        running, aliases.get("counting"), aliases.get("is_running")
    )
    if running_out is None:
        running_out = _bit_signal()

    precision_latched_out = _first_port(
        precision_latched, aliases.get("precision_mode")
    )
    if precision_latched_out is None:
        precision_latched_out = _precision_signal()

    @instance
    def comb():
        start_seen = False
        adjust_seen = False
        preset_seen = False
        counting = False
        preset_fault = False
        precision_mode = 0
        last_report = REPORT_IDLE

        while True:
            yield clock.posedge, reset.posedge

            if reset:
                counting = False
                start_seen = False
                adjust_seen = False
                preset_seen = False
                preset_fault = False
                precision_mode = 0
                last_report = REPORT_RESET

                tens.next = 0
                ones.next = 0
                tenths.next = 0

                report_port.next = last_report
                error_out.next = 0
                preset_error_out.next = 0
                preset_ack_out.next = 0
                preset_reject_out.next = 0
                tick_ack_out.next = 0
                back_ack_out.next = 0
                adjust_ack_out.next = 0
                start_ack_out.next = 0
                stop_ack_out.next = 0
                accepted_out.next = 0
                running_out.next = 0
                precision_latched_out.next = 0

            else:
                start_rise = False
                if startstop:
                    if not start_seen:
                        start_rise = True
                    start_seen = True
                else:
                    start_seen = False
                if start_rise:
                    counting = not counting

                adjust_rise = False
                if adjust_port:
                    if not adjust_seen:
                        adjust_rise = True
                    adjust_seen = True
                else:
                    adjust_seen = False

                preset_rise = False
                if preset_port:
                    if not preset_seen:
                        preset_rise = True
                    preset_seen = True
                else:
                    preset_seen = False

                precision_mode = int(precision_port)

                current_tens = int(tens)
                current_ones = int(ones)
                current_tenths = int(tenths)
                next_tens = current_tens
                next_ones = current_ones
                next_tenths = current_tenths

                tick_accepted = False
                back_accepted = False
                adjust_forward_accepted = False
                preset_loaded = False
                preset_rejected = False
                report_code = REPORT_IDLE

                if preset_rise:
                    candidate_tens = int(preset_tens_port)
                    candidate_ones = int(preset_ones_port)
                    candidate_tenths = int(preset_tenths_port)

                    if (
                        candidate_tens >= 0
                        and candidate_tens <= 5
                        and candidate_ones >= 0
                        and candidate_ones <= 9
                        and candidate_tenths >= 0
                        and candidate_tenths <= 9
                    ):
                        next_tens = candidate_tens
                        next_ones = candidate_ones
                        next_tenths = candidate_tenths
                        preset_loaded = True
                        preset_fault = False
                    else:
                        preset_rejected = True
                        preset_fault = True

                if preset_loaded:
                    pass
                elif adjust_rise:
                    if direction_port:
                        if current_tenths < 9:
                            next_tenths = current_tenths + 1
                        else:
                            next_tenths = 0
                            if current_ones < 9:
                                next_ones = current_ones + 1
                            else:
                                next_ones = 0
                                if current_tens < 5:
                                    next_tens = current_tens + 1
                                else:
                                    next_tens = 0
                        adjust_forward_accepted = True
                    elif current_tenths > 0:
                        next_tenths = current_tenths - 1
                    else:
                        next_tenths = 9
                        if current_ones > 0:
                            next_ones = current_ones - 1
                        else:
                            next_ones = 9
                            if current_tens > 0:
                                next_tens = current_tens - 1
                            else:
                                next_tens = 5
                    if not adjust_forward_accepted:
                        back_accepted = True
                elif counting:
                    if current_tenths == 9:
                        next_tenths = 0
                        if current_ones == 9:
                            next_ones = 0
                            if current_tens == 5:
                                next_tens = 0
                            else:
                                next_tens = current_tens + 1
                        else:
                            next_ones = current_ones + 1
                    else:
                        next_tenths = current_tenths + 1
                    tick_accepted = True

                tens.next = next_tens
                ones.next = next_ones
                tenths.next = next_tenths

                if preset_loaded:
                    report_code = REPORT_PRESET_OK
                elif preset_rejected:
                    report_code = REPORT_PRESET_INVALID
                elif back_accepted:
                    report_code = REPORT_BACK
                elif adjust_forward_accepted:
                    report_code = REPORT_ADJUST_FORWARD
                elif tick_accepted:
                    report_code = REPORT_TICK
                elif start_rise:
                    if counting:
                        report_code = REPORT_START
                    else:
                        report_code = REPORT_PAUSE

                if report_code != REPORT_IDLE:
                    last_report = report_code
                report_port.next = last_report
                error_out.next = 1 if preset_rejected else 0
                preset_error_out.next = 1 if preset_fault else 0
                preset_ack_out.next = 1 if preset_loaded else 0
                preset_reject_out.next = 1 if preset_rejected else 0
                tick_ack_out.next = 1 if tick_accepted else 0
                back_ack_out.next = 1 if back_accepted else 0
                adjust_ack_out.next = (
                    1 if back_accepted or adjust_forward_accepted else 0
                )
                start_ack_out.next = 1 if start_rise else 0
                stop_ack_out.next = (
                    1 if start_rise and not counting else 0
                )
                accepted_out.next = (
                    1
                    if (
                        tick_accepted
                        or back_accepted
                        or adjust_forward_accepted
                        or start_rise
                        or preset_loaded
                        or preset_rejected
                    )
                    else 0
                )
                running_out.next = 1 if counting else 0
                precision_latched_out.next = precision_mode

    return comb


def _TimeCountLegacy(tens, ones, tenths, startstop, reset, clock):

    """Original 3 digit time counter in seconds and tenths of a second."""

    @instance
    def comb():
        seen = False
        counting = False

        while True:
            yield clock.posedge, reset.posedge

            if reset:
                tens.next = 0
                ones.next = 0
                tenths.next = 0
                seen = False
                counting = False

            else:
                if startstop and not seen:
                    seen = True
                    counting = not counting
                elif not startstop:
                    seen = False

                if counting:
                    if tenths == 9:
                        tenths.next = 0
                        if ones == 9:
                            ones.next = 0
                            if tens == 5:
                                tens.next = 0
                            else:
                                tens.next = tens + 1
                        else:
                            ones.next = ones + 1
                    else:
                        tenths.next = tenths + 1

    return comb


_LEGACY_PORT_NAMES = {
    "tens",
    "ones",
    "tenths",
    "startstop",
    "reset",
    "clock",
}


def TimeCount(
    tens=None,
    ones=None,
    tenths=None,
    startstop=None,
    reset=None,
    clock=None,
    *extra_args,
    **extra_kwargs,
):
    """Compatibility entry point for the original and enhanced stopwatch.

    Calls using only the original six ports instantiate the unchanged legacy
    counter.  Any additional positional control or supported keyword selects
    :func:`AdjustableTimeCount`.
    """

    has_extension = bool(extra_args) or any(
        name not in _LEGACY_PORT_NAMES for name in extra_kwargs
    )
    if not has_extension:
        return _TimeCountLegacy(
            tens, ones, tenths, startstop, reset, clock
        )

    return AdjustableTimeCount(
        tens,
        ones,
        tenths,
        startstop,
        reset,
        clock,
        *extra_args,
        **extra_kwargs,
    )


TimeCounter = TimeCount
LegacyTimeCount = _TimeCountLegacy
