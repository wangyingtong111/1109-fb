#
# This file is part of LiteScope.
#
# Copyright (c) 2015-2026 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2019 kees.jongenburger <kees.jongenburger@gmail.com>
# Copyright (c) 2018 Sean Cross <sean@xobs.io>
# SPDX-License-Identifier: BSD-2-Clause

import os
import re
import sys
import time

from migen import *

from litescope.software.dump.common import *
from litescope.software.dump import *

import csv


# Numeric trigger modes and event state codes (mirror litescope.core).
NUMERIC_MODE_EQUAL = 0
NUMERIC_MODE_LOWER = 1
NUMERIC_MODE_UPPER = 2
NUMERIC_MODE_RANGE = 3

NUMERIC_STATE_NAMES = {
    0: "below_lower",
    1: "at_lower",
    2: "in_range",
    3: "at_upper",
    4: "above_upper",
    5: "equal",
    6: "above_bound",
    7: "invalid",
}

NUMERIC_MODE_NAMES = {
    0: "equal",
    1: "lower",
    2: "upper",
    3: "range",
}

NUMERIC_STATUS_PENDING  = 1 << 0
NUMERIC_STATUS_OVERFLOW = 1 << 1
NUMERIC_STATUS_INVALID  = 1 << 2
NUMERIC_STATUS_ENABLED  = 1 << 3


class LiteScopeAnalyzerDriver:
    # Logging / UI helpers -------------------------------------------------------------------------
    def _log(self, msg):
        if self.debug:
            print(f"{self.name}: {msg}")

    def _progress(self, cur, total, width=20):
        # Only show progress when debugging (keeps normal usage quiet and preserves scripts' stdout).
        if not self.debug:
            return
        if total <= 0:
            return
        if cur < 0:
            cur = 0
        if cur > total:
            cur = total
        done = (width * cur) // total
        sys.stdout.write(f"\r{self.name}: [{'='*done}{' '*(width-done)}] {(100*cur)//total}%")
        sys.stdout.flush()

    def _progress_end(self):
        if self.debug:
            sys.stdout.write("\n")
            sys.stdout.flush()

    def _limit_samples(self, data, max_samples):
        if max_samples is None:
            return data
        if max_samples < 0:
            raise ValueError("max_samples must be >= 0")
        limited = DumpData(data.width)
        limited.extend(list(data)[:max_samples])
        return limited

    # Driver --------------------------------------------------------------------------------------
    def __init__(self, regs, name, config_csv=None, debug=False):
        self.regs = regs
        self.name = name
        self.config_csv = config_csv
        if self.config_csv is None:
            self.config_csv = name + ".csv"
        self.debug = debug
        self.get_config()
        self.get_layouts()
        self.build()
        self.group = 0
        self.rle_enabled = False
        self.subsampling = 1
        self.data = DumpData(self.data_width)

        self.offset = 0
        self.length = None

        # Configured trigger terms (mask, value); loaded into the gateware on each run() since
        # the trigger memory consumes its terms on every capture.
        self.trigger_terms = []
        self.numeric_config = None
        self.numeric_events = []

        # Disable trigger. Leave the storage enable as is: with it cleared, the storage drains its
        # memory through the read path and a capture still waiting to be uploaded (taken by
        # another script, before a reconnection) would be lost. run() and clear() write it.
        self.trigger_enable.write(0)
        if hasattr(self, "rle_enable"):
            self.rle_enable.write(0)

    def get_config(self):
        csv_reader = csv.reader(open(self.config_csv), delimiter=',', quotechar='#')
        for item in csv_reader:
            if len(item) < 4:
                continue
            t, g, n, v = item[:4]
            if t == "config":
                setattr(self, n, int(v))
        self.storage_width     = getattr(self, "storage_width", self.data_width)
        self.with_rle          = getattr(self, "with_rle", 0)
        self.rle_length        = getattr(self, "rle_length", 0)
        self.subsampler_width = getattr(self, "subsampler_width", 16)

    def get_layouts(self):
        self.layouts = {}
        self.enums   = {}
        csv_reader = csv.reader(open(self.config_csv), delimiter=',', quotechar='#')
        for item in csv_reader:
            if len(item) < 4:
                continue
            t, g, n, v = item[:4]
            if t == "signal":
                try:
                    self.layouts[int(g)].append((n, int(v)))
                except:
                    self.layouts[int(g)] = [(n, int(v))]
            if t == "enum" and len(item) >= 5:
                self.enums.setdefault((int(g), n), {})[int(v, 0)] = item[4]

    def build(self):
        for key, value in self.regs.d.items():
            if self.name == key[:len(self.name)]:
                key = key.replace(self.name + "_", "")
                setattr(self, key, value)
        # Group-aware signal offsets/masks: triggers must resolve a signal's position in the
        # currently selected group (a signal present in several groups can sit at different
        # positions in each).
        self.signal_offsets = {}
        self.signal_masks   = {}
        for group, signals in self.layouts.items():
            value = 1
            for name, length in signals:
                self.signal_offsets[(group, name)] = value
                value = value*(2**length)
            value = 0
            for name, length in signals:
                self.signal_masks[(group, name)] = (2**length-1) << value
                value += length
        # Keep the flat <name>_o/<name>_m attributes for compatibility; warn when a signal is
        # ambiguous across groups (the flat attribute then reflects the last group only).
        ambiguous = set()
        for (group, name), offset in self.signal_offsets.items():
            mask = self.signal_masks[(group, name)]
            if hasattr(self, name + "_o") and \
               ((getattr(self, name + "_o") != offset) or (getattr(self, name + "_m") != mask)):
                ambiguous.add(name)
            setattr(self, name + "_o", offset)
            setattr(self, name + "_m", mask)
        for name in sorted(ambiguous):
            print(f"{self.name}: warning: signal '{name}' is present in several groups at "
                   "different positions; triggers resolve it in the selected group.", file=sys.stderr)

    def _check_signal(self, name):
        # A signal missing from the selected group must not resolve to its position in another
        # group (the trigger would compare bits of an unrelated signal).
        if (self.group, name) not in self.signal_offsets:
            signals = [n for n, _ in self.layouts.get(self.group, [])]
            raise ValueError("Signal {} not in group {}: {}".format(name, self.group, signals))

    def _signal_offset(self, name):
        self._check_signal(name)
        return self.signal_offsets[(self.group, name)]

    def _signal_mask(self, name):
        self._check_signal(name)
        return self.signal_masks[(self.group, name)]

    def configure_group(self, value):
        # An unknown group selects group 0 in the gateware: the capture would not match the layout.
        if value not in self.layouts:
            raise ValueError("Group {} not in analyzer groups {}".format(value, sorted(self.layouts)))
        self.group = value
        self.mux_value.write(value)

    def add_trigger(self, value=0, mask=0, cond=None):
        if cond is not None:
            for k, v in cond.items():
                # Check for binary/hexa expressions
                mb = re.match("0b([01x]+)",  v)
                mx = re.match("0x([0-fx]+)", v)
                m  = mb or mx
                if m is not None:
                    b = m.group(1)
                    v = 0
                    m = 0
                    for c in b:
                        v <<= 4 if mx is not None else 1
                        m <<= 4 if mx is not None else 1
                        if c != "x":
                            v |= int(c, 16 if mx is not None else 2 )
                            m |= 0xf if mx is not None else 0b1
                    value |= self._signal_mask(k) & (self._signal_offset(k)*v)
                    mask  |= self._signal_mask(k) & (self._signal_offset(k)*m)
                # Else convert to int
                else:
                    value |= self._signal_mask(k) & (self._signal_offset(k)*int(v, 0))
                    mask  |= self._signal_mask(k)
        self.trigger_terms.append((mask, value))

    def add_rising_edge_trigger(self, name):
        self.add_trigger(self._signal_offset(name)*0, self._signal_mask(name))
        self.add_trigger(self._signal_offset(name)*1, self._signal_mask(name))

    def add_falling_edge_trigger(self, name):
        self.add_trigger(self._signal_offset(name)*1, self._signal_mask(name))
        self.add_trigger(self._signal_offset(name)*0, self._signal_mask(name))

    # Numeric (signed/unsigned) trigger -------------------------------------------------------
    def _numeric_mode_code(self, mode):
        if mode is None:
            return None
        if isinstance(mode, int):
            if mode not in NUMERIC_MODE_NAMES:
                raise ValueError(f"Unknown numeric trigger mode: {mode}")
            return mode
        aliases = {
            "equal": NUMERIC_MODE_EQUAL, "eq": NUMERIC_MODE_EQUAL, "==": NUMERIC_MODE_EQUAL,
            "lower": NUMERIC_MODE_LOWER, "ge": NUMERIC_MODE_LOWER, ">=": NUMERIC_MODE_LOWER,
            "upper": NUMERIC_MODE_UPPER, "le": NUMERIC_MODE_UPPER, "<=": NUMERIC_MODE_UPPER,
            "range": NUMERIC_MODE_RANGE, "between": NUMERIC_MODE_RANGE,
        }
        key = str(mode).strip().lower()
        if key not in aliases:
            raise ValueError(f"Unknown numeric trigger mode: {mode}")
        return aliases[key]

    def _encode_numeric_value(self, value, width, signed, what):
        if value is None:
            return 0
        if isinstance(value, str):
            value = int(value, 0)
        if not isinstance(value, int):
            raise TypeError(f"{what} must be an integer or integer string")
        if signed:
            minimum = -(1 << (width - 1))
            maximum = (1 << (width - 1)) - 1
        else:
            minimum = 0
            maximum = (1 << width) - 1
        if not minimum <= value <= maximum:
            contract = "signed two's complement" if signed else "unsigned"
            raise ValueError(
                f"{what} {value} is not representable in a {width}-bit {contract} field "
                f"[{minimum}, {maximum}]"
            )
        return value & ((1 << width) - 1)

    def _numeric_field(self, name, field_width, field_shift):
        if name is None:
            width = self.data_width if field_width is None else field_width
            shift = 0 if field_shift is None else field_shift
            mask = ((1 << width) - 1) << shift
            return width, shift, mask

        self._check_signal(name)
        signals = dict(self.layouts[self.group])
        if name not in signals:
            raise ValueError(f"Signal {name} not in group {self.group}")
        width = signals[name] if field_width is None else field_width
        if field_shift is None:
            # signal_offsets stores 2**bit_position (the existing packing multiplier).
            shift = log2_int(self.signal_offsets[(self.group, name)])
        else:
            shift = field_shift
        mask = self.signal_masks[(self.group, name)]
        if shift + width > self.data_width:
            raise ValueError(f"Numeric field {name} exceeds the {self.data_width}-bit sample word")
        return width, shift, mask

    def add_numeric_trigger(self, name=None, *, signed=False, mode=None,
                                  equal=None, lower=None, upper=None,
                                  field_width=None, field_shift=None,
                                  enable=True, load=True):
        """Configure the gateware numeric comparator and event log.

        ``name`` selects a signal in the current group; ``None`` compares the
        whole packed group word. Values use the selected numeric contract:
        signed values may be negative, unsigned values must be non-negative.
        Mode ``lower`` matches ``sample >= lower``, ``upper`` matches
        ``sample <= upper`` and ``range`` matches inclusive ``[lower, upper]``.
        """
        width, shift, mask = self._numeric_field(name, field_width, field_shift)
        mode_code = self._numeric_mode_code(mode)
        if mode_code is None:
            if equal is not None:
                mode_code = NUMERIC_MODE_EQUAL
            elif lower is not None and upper is not None:
                mode_code = NUMERIC_MODE_RANGE
            elif lower is not None:
                mode_code = NUMERIC_MODE_LOWER
            elif upper is not None:
                mode_code = NUMERIC_MODE_UPPER
            else:
                mode_code = NUMERIC_MODE_EQUAL
                equal = 0

        signed = bool(signed)
        threshold_raw = self._encode_numeric_value(equal, width, signed, "equal threshold")
        lower_raw = self._encode_numeric_value(lower, width, signed, "lower bound")
        upper_raw = self._encode_numeric_value(upper, width, signed, "upper bound")

        if mode_code == NUMERIC_MODE_EQUAL and equal is None:
            threshold_raw = 0
        if mode_code == NUMERIC_MODE_LOWER and lower is None:
            raise ValueError("A lower numeric trigger requires lower=")
        if mode_code == NUMERIC_MODE_UPPER and upper is None:
            raise ValueError("An upper numeric trigger requires upper=")
        if mode_code == NUMERIC_MODE_RANGE:
            if lower is None or upper is None:
                raise ValueError("A numeric range trigger requires both lower= and upper=")
            if signed:
                lower_value = lower if isinstance(lower, int) else int(lower, 0)
                upper_value = upper if isinstance(upper, int) else int(upper, 0)
            else:
                lower_value = lower_raw
                upper_value = upper_raw
            if lower_value > upper_value:
                raise ValueError(f"Numeric range is impossible: lower {lower} > upper {upper}")

        config = {
            "name": name,
            "group": self.group,
            "signed": signed,
            "mode": mode_code,
            "mode_name": NUMERIC_MODE_NAMES[mode_code],
            "width": width,
            "shift": shift,
            "mask": mask,
            "equal": threshold_raw,
            "lower": lower_raw,
            "upper": upper_raw,
        }
        self.numeric_config = config
        if load:
            self._load_numeric_config(config, enable=enable)
        return config

    # Compatibility/descriptive alias for the configuration-style name.
    configure_numeric_trigger = add_numeric_trigger

    def _load_numeric_config(self, config=None, enable=None):
        config = config or self.numeric_config
        if config is None:
            return
        self.trigger_numeric_enable.write(0)
        self.trigger_numeric_field_mask.write(config["mask"])
        self.trigger_numeric_field_shift.write(config["shift"])
        self.trigger_numeric_signed.write(int(config["signed"]))
        self.trigger_numeric_mode.write(config["mode"])
        self.trigger_numeric_threshold.write(config["equal"])
        self.trigger_numeric_lower.write(config["lower"])
        self.trigger_numeric_upper.write(config["upper"])
        self.trigger_numeric_event_clear.write(1)
        self.clear_numeric_events()
        if enable is not None:
            self.trigger_numeric_enable.write(int(bool(enable)))

    def numeric_status(self):
        status = self.trigger_numeric_status.read()
        return {
            "raw": status,
            "pending": bool(status & NUMERIC_STATUS_PENDING),
            "overflow": bool(status & NUMERIC_STATUS_OVERFLOW),
            "invalid": bool(status & NUMERIC_STATUS_INVALID),
            "enabled": bool(status & NUMERIC_STATUS_ENABLED),
            "mode": (status >> 4) & 0x3,
            "signed": bool(status & 0x40),
            "lost_nonzero": bool(status & 0x80),
            "event_count": self.trigger_numeric_event_count.read(),
            "lost_count": self.trigger_numeric_event_lost.read(),
        }

    def clear_numeric_events(self):
        # Drain the bounded event FIFO through its pop register. The hardware
        # keeps the oldest records and reports dropped events via lost_count.
        for _ in range(1 << 16):
            status = self.trigger_numeric_status.read()
            if not (status & NUMERIC_STATUS_PENDING):
                return 0
            self.trigger_numeric_event_pop.write(1)
        raise TimeoutError("Numeric event FIFO drain did not complete")

    def read_numeric_events(self, max_events=None, pop=True):
        events = []
        config = self.numeric_config or {}
        width = config.get("width", self.data_width)
        signed = bool(config.get("signed", False))
        field_mask = config.get("mask", (1 << self.data_width) - 1)
        field_shift = config.get("shift", 0)

        while max_events is None or len(events) < max_events:
            status = self.trigger_numeric_status.read()
            if not (status & NUMERIC_STATUS_PENDING):
                break
            info = self.trigger_numeric_event_info.read()
            sample = self.trigger_numeric_event_sample.read()
            group = self.trigger_numeric_event_group.read()
            raw = self.trigger_numeric_event_data.read()
            extended = self.trigger_numeric_event_value.read()

            event_signed = bool(info & 0x10)
            mode = (info >> 5) & 0x3
            state = info & 0x0F
            field_raw = (raw & field_mask) >> field_shift
            value = self._decode_numeric_value(extended, self.data_width, event_signed)
            field_value = self._decode_numeric_value(field_raw, width, event_signed)
            event = {
                "sample": sample,
                "sample_index": sample,
                "position": sample,
                "group": group,
                "group_id": group,
                "bitmap": raw,
                "raw": raw,
                "data": raw,
                "field_raw": field_raw,
                "value": value,
                "numeric_value": value,
                "field_value": field_value,
                "signed": event_signed,
                "mode": mode,
                "mode_name": NUMERIC_MODE_NAMES.get(mode, f"unknown_{mode}"),
                "state": state,
                "state_name": NUMERIC_STATE_NAMES.get(state, f"unknown_{state}"),
                "info": info,
            }
            events.append(event)
            self.numeric_events.append(event)
            if pop:
                self.trigger_numeric_event_pop.write(1)
        return events

    @staticmethod
    def _decode_numeric_value(raw, width, signed):
        mask = (1 << width) - 1
        value = int(raw) & mask
        if signed and value & (1 << (width - 1)):
            return value - (1 << width)
        return value

    read_trigger_events = read_numeric_events
    get_numeric_status = numeric_status
    clear_trigger_events = clear_numeric_events

    def _load_trigger_terms(self, timeout=1.0):
        # Disarm the trigger; the gateware flushes any leftover terms (previous capture,
        # aborted sequence) on the falling edge of enable.
        self.trigger_enable.write(0)
        # The flush lasts until the term memory is empty: poll done (trigger memory empty) so
        # that the reload below cannot race the flush.
        deadline = time.time() + timeout
        for _ in range(2):
            while not self.trigger_done.read():
                if time.time() > deadline:
                    raise TimeoutError("Trigger memory flush timeout")
        # (Re-)load the configured terms so a capture can be re-run without reconfiguring:
        # the trigger memory consumes its terms on every capture.
        for mask, value in self.trigger_terms:
            if self.trigger_mem_full.read():
                raise ValueError("Trigger memory full, too much conditions")
            self.trigger_mem_mask.write(mask)
            self.trigger_mem_value.write(value)
            self.trigger_mem_write.write(1)

    def configure_trigger(self, value=0, mask=0, cond=None):
        self.add_trigger(value, mask, cond)

    def configure_subsampler(self, value):
        if value < 1:
            raise ValueError("Subsampling must be >= 1")
        max_subsampling = 2**self.subsampler_width
        if value > max_subsampling:
            raise ValueError("Subsampling must be <= {:d}".format(max_subsampling))
        self.subsampling = value
        self.subsampler_value.write(value-1)

    def configure_rle(self, enable=True):
        if not self.with_rle or not hasattr(self, "rle_enable"):
            if enable:
                raise ValueError("RLE is not available on this analyzer")
            self.rle_enabled = False
            return
        self.rle_enabled = bool(enable)
        self.rle_enable.write(int(enable))

    def run(self, offset=0, length=None):
        if length is None:
            length = self.depth
        assert offset < self.depth
        assert length <= self.depth
        # The trigger sample is at index offset: offset >= length would only capture pre-trigger
        # samples (and more than length words).
        assert offset < length, "offset ({}) must be < length ({})".format(offset, length)
        self.offset = offset
        self.length = length
        if self.debug:
            self._log(f"run (offset={offset}, length={length})")
        # Disarm the trigger and reload its terms first: a previous capture leaves the trigger
        # armed with an empty (fully consumed) term memory, whose hit output is a constant
        # level that would otherwise fire the re-armed storage immediately. With the terms
        # reloaded, hit stays low until a real match.
        self._load_trigger_terms()
        self.storage_offset.write(offset)
        self.storage_length.write(length)
        # Storage arms on the rising edge of enable: clear it first so run() also re-arms
        # after a previous capture on the same driver instance.
        self.storage_enable.write(0)
        self.storage_enable.write(1)
        self.trigger_enable.write(1)

    def clear(self):
        self.data = DumpData(self.data_width)
        self.offset = 0
        self.length = None
        self.rle_enabled = False
        self.trigger_terms = []
        self.numeric_config = None
        self.numeric_events = []
        self.trigger_enable.write(0)
        self.storage_enable.write(0)
        if hasattr(self, "trigger_numeric_enable"):
            self.trigger_numeric_enable.write(0)
        if hasattr(self, "rle_enable"):
            self.rle_enable.write(0)

    def done(self):
        return self.storage_done.read()

    def wait_done(self, delay=0.2):
        if self.debug:
            self._log(f"wait_done (delay={delay}s)")
        while not self.done():
            if delay:
                time.sleep(delay)

    def upload(self, max_samples=None):
        # Once done, the storage memory drains into the read path (CDC, width converter) and
        # mem_level no longer counts these words: read the configured length when known.
        length = self.storage_mem_level.read()
        if self.length is not None:
            length = self.length
        if self.debug:
            self._log(f"upload (words={length})")

        remaining = length
        swpw = (self.storage_width + 31) // 32 # Sub-Words per word
        mwbl = 192 // swpw                     # Max Burst len (in # of words)
        storage_data = DumpData(self.storage_width)

        cur = 0
        self._progress(0, length)

        while remaining > 0:
            rdw  = min(remaining, mwbl)
            rdsw = rdw * swpw
            datas = self.storage_mem_data.readfn(self.storage_mem_data.addr, length=rdsw, burst="fixed")

            for i, sv in enumerate(datas):
                j = i % swpw
                if j == 0:
                    v = 0
                v |= sv << (32 * j)
                if j == (swpw - 1):
                    storage_data.append(v)

            remaining -= rdw
            cur += rdw
            self._progress(cur, length)

        self._progress_end()
        if self.with_rle:
            if self.rle_enabled:
                self.data = storage_data.decode_rle(data_width=self.data_width)
            else:
                data_mask = 2**self.data_width - 1
                self.data = DumpData(self.data_width)
                self.data.extend([d & data_mask for d in storage_data])
        else:
            self.data = storage_data
        self.data = self._limit_samples(self.data, max_samples)
        return self.data

    def save(self, filename, samplerate=None, flatten=False):
        if samplerate is None:
            samplerate = self.samplerate / self.subsampling
        if self.debug:
            self._log(f"write {filename}")

        name, ext = os.path.splitext(filename)
        if ext == ".vcd":
            dump = VCDDump(samplerate=samplerate)
        elif ext == ".csv":
            dump = CSVDump()
        elif ext == ".py":
            dump = PythonDump()
        elif ext == ".json":
            dump = JSONDump()
        elif ext == ".sr":
            dump = SigrokDump(samplerate=samplerate)
        else:
            raise NotImplementedError
        if not flatten:
            enums = {
                name: self.enums[(self.group, name)]
                for name, width in self.layouts[self.group]
                if (self.group, name) in self.enums
            }
            dump.add_from_layout(self.layouts[self.group], self.data, enums=enums)
        else:
            dump.add_from_layout_flatten(self.layouts[self.group], self.data)
        dump.add_scope_clk()
        dump.add_scope_trig(self.offset)

        if ext == ".vcd" and not flatten:
            gtkw_filters = self.write_gtkw_filters(filename)
            if gtkw_filters:
                dump.write(filename, gtkw_filters=gtkw_filters)
            else:
                dump.write(filename)
        else:
            dump.write(filename)

    def write_gtkw_filters(self, filename):
        gtkw_filters = {}
        dirname      = os.path.dirname(filename)
        basename     = os.path.splitext(os.path.basename(filename))[0]
        for name, width in self.layouts[self.group]:
            enum = self.enums.get((self.group, name), None)
            if enum is None:
                continue
            filter_name = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{basename}_{name}.txt")
            filter_path = os.path.join(dirname, filter_name)
            with open(filter_path, "w") as f:
                for value, label in sorted(enum.items()):
                    f.write(f"{value} {label}\n")
            gtkw_filters[name] = filter_path
        return gtkw_filters

    def get_instant_value(self, group, name):
        self.data = DumpData(self.data_width)
        self.debug = False
        self.configure_group(group)
        self.trigger_terms = []
        self.configure_trigger()
        self.configure_subsampler(1)
        self.run(0, 1)
        self.wait_done()
        self.upload()
        min_idx = log2_int(self._signal_offset(name))
        max_idx = min_idx + log2_int((self._signal_mask(name) >> min_idx) + 1)
        return self.data[min_idx:max_idx][0]
