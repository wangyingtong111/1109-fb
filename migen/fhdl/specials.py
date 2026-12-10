from operator import itemgetter

from migen.fhdl.structure import *
from migen.fhdl.structure import _Value
from migen.fhdl.module import *
from migen.fhdl.bitcontainer import bits_for, value_bits_sign
from migen.fhdl.tools import *
from migen.fhdl.tracer import get_obj_var_name
from migen.fhdl.verilog import _printexpr as verilog_printexpr


__all__ = ["TSTriple", "Instance", "Memory",
    "READ_FIRST", "WRITE_FIRST", "NO_CHANGE"]


class Special(DUID):
    def iter_expressions(self):
        for x in []:
            yield x

    def rename_clock_domain(self, old, new):
        for obj, attr, direction in self.iter_expressions():
            rename_clock_domain_expr(getattr(obj, attr), old, new)

    def list_clock_domains(self):
        r = set()
        for obj, attr, direction in self.iter_expressions():
            r |= list_clock_domains_expr(getattr(obj, attr))
        return r

    def list_ios(self, ins, outs, inouts):
        r = set()
        for obj, attr, direction in self.iter_expressions():
            if (direction == SPECIAL_INPUT and ins) \
              or (direction == SPECIAL_OUTPUT and outs) \
              or (direction == SPECIAL_INOUT and inouts):
                signals = list_signals(getattr(obj, attr))
                r.update(signals)
        return r


class _TristateModule(Module):
    def __init__(self, target, o, oe, i):
        self.comb += [
            target.o.eq(o),
            target.oe.eq(oe)
        ]
        if i is not None:
            self.comb += i.eq(target.i)


class Tristate(Special):
    def __init__(self, target, o, oe, i=None):
        Special.__init__(self)
        self._isrecord = hasattr(target, "o") and hasattr(target, "oe")
        if not self._isrecord:
            self.target = wrap(target)
        else:
            self.target = target
            self._target_o = target.o
            self._target_oe = target.oe
            self._target_i = getattr(target, "i", None)
            if i is not None and not hasattr(target, "i"):
                raise ValueError("target has to have i field if parameter i is not None")
        self.o = wrap(o)
        self.oe = wrap(oe)
        self.i = wrap(i) if i is not None else None

    def iter_expressions(self):
        if not self._isrecord:
            tri_attr_context = [
                ("target", SPECIAL_INOUT)
            ]
        else:
            tri_attr_context = [
                ("_target_o", SPECIAL_OUTPUT),
                ("_target_oe", SPECIAL_OUTPUT),
                ("_target_i", SPECIAL_INPUT)
            ]
        tri_attr_context += [
            ("o", SPECIAL_INPUT),
            ("oe", SPECIAL_INPUT),
            ("i", SPECIAL_OUTPUT)
        ]
        for attr, target_context in tri_attr_context:
            if getattr(self, attr) is not None:
                yield self, attr, target_context

    @staticmethod
    def lower(tristate):
        if not tristate._isrecord:
            return None
        else:
            return _TristateModule(tristate.target, tristate.o, tristate.oe, tristate.i)

    @staticmethod
    def emit_verilog(tristate, ns, add_data_file):
        assert(not tristate._isrecord)
        def pe(e):
            return verilog_printexpr(ns, e)[0]
        w, s = value_bits_sign(tristate.target)
        r = "assign " + pe(tristate.target) + " = " \
            + pe(tristate.oe) + " ? " + pe(tristate.o) \
            + " : " + str(w) + "'bz;\n"
        if tristate.i is not None:
            r += "assign " + pe(tristate.i) + " = " + pe(tristate.target) + ";\n"
        r += "\n"
        return r


class TSTriple:
    def __init__(self, bits_sign=None, min=None, max=None, reset_o=0, reset_oe=0, reset_i=0,
                 name=None):
        self.o = Signal(bits_sign, min=min, max=max, reset=reset_o,
                        name=None if name is None else name + "_o")
        self.oe = Signal(reset=reset_oe,
                         name=None if name is None else name + "_oe")
        self.i = Signal(bits_sign, min=min, max=max, reset=reset_i,
                        name=None if name is None else name + "_i")

    def get_tristate(self, target):
        return Tristate(target, self.o, self.oe, self.i)

    def __len__(self):
        return len(self.o)


class Instance(Special):
    class _IO:
        def __init__(self, name, expr=None):
            self.name = name
            if expr is None:
                expr = Signal()
            self.expr = wrap(expr)
    class Input(_IO):
        pass
    class Output(_IO):
        pass
    class InOut(_IO):
        pass
    class Parameter:
        def __init__(self, name, value):
            self.name = name
            if isinstance(value, (int, bool)):
                value = Constant(value)
            self.value = value
    class PreformattedParam(str):
        pass

    def __init__(self, of, *items, name="", synthesis_directive=None,
            attr=None, **kwargs):
        Special.__init__(self)
        self.of = of
        if name:
            self.name_override = name
        else:
            self.name_override = of
        self.items = list(items)
        self.synthesis_directive = synthesis_directive
        if attr is None:
            attr = set()
        self.attr = attr
        for k, v in sorted(kwargs.items(), key=itemgetter(0)):
            try:
                item_type, item_name = k.split("_", maxsplit=1)
            except ValueError:
                raise TypeError("Wrong format for value '" + str(k) +
                                "', format should be 'type_name'")

            item_class = {
                "i": Instance.Input,
                "o": Instance.Output,
                "io": Instance.InOut,
                "p": Instance.Parameter
            }[item_type]
            self.items.append(item_class(item_name, v))

    def get_io(self, name):
        for item in self.items:
            if isinstance(item, Instance._IO) and item.name == name:
                return item.expr

    def iter_expressions(self):
        for item in self.items:
            if isinstance(item, Instance.Input):
                yield item, "expr", SPECIAL_INPUT
            elif isinstance(item, Instance.Output):
                yield item, "expr", SPECIAL_OUTPUT
            elif isinstance(item, Instance.InOut):
                yield item, "expr", SPECIAL_INOUT

    @staticmethod
    def emit_verilog(instance, ns, add_data_file):
        r = instance.of + " "
        parameters = list(filter(lambda i: isinstance(i, Instance.Parameter), instance.items))
        if parameters:
            r += "#(\n"
            firstp = True
            for p in parameters:
                if not firstp:
                    r += ",\n"
                firstp = False
                r += "\t." + p.name + "("
                if isinstance(p.value, Constant):
                    r += verilog_printexpr(ns, p.value)[0]
                elif isinstance(p.value, float):
                    r += str(p.value)
                elif isinstance(p.value, Instance.PreformattedParam):
                    r += p.value
                elif isinstance(p.value, str):
                    r += "\"" + p.value + "\""
                else:
                    raise TypeError
                r += ")"
            r += "\n) "
        r += ns.get_name(instance)
        if parameters: r += " "
        r += "(\n"
        firstp = True
        for p in instance.items:
            if isinstance(p, Instance._IO):
                name_inst = p.name
                name_design = verilog_printexpr(ns, p.expr)[0]
                if not firstp:
                    r += ",\n"
                firstp = False
                r += "\t." + name_inst + "(" + name_design + ")"
        if not firstp:
            r += "\n"
        if instance.synthesis_directive is not None:
            synthesis_directive = "/* synthesis {} */".format(instance.synthesis_directive)
            r += ")" + synthesis_directive + ";\n\n"
        else:
            r += ");\n\n"
        return r


(READ_FIRST, WRITE_FIRST, NO_CHANGE) = range(3)


class _MemoryPort(Special):
    def __init__(self, adr, dat_r, we=None, dat_w=None,
      async_read=False, re=None, we_granularity=0, mode=WRITE_FIRST,
      clock_domain="sys"):
        Special.__init__(self)
        self.adr = adr
        self.dat_r = dat_r
        self.we = we
        self.dat_w = dat_w
        self.async_read = async_read
        self.re = re
        self.we_granularity = we_granularity
        self.mode = mode
        self.clock = ClockSignal(clock_domain)

    def iter_expressions(self):
        for attr, target_context in [
          ("adr", SPECIAL_INPUT),
          ("we", SPECIAL_INPUT),
          ("dat_w", SPECIAL_INPUT),
          ("re", SPECIAL_INPUT),
          ("dat_r", SPECIAL_OUTPUT),
          ("clock", SPECIAL_INPUT)]:
            yield self, attr, target_context

    @staticmethod
    def emit_verilog(port, ns, add_data_file):
        return ""  # done by parent Memory object


class _MemoryLocation(_Value):
    def __init__(self, memory, index):
        _Value.__init__(self)
        self.memory = memory
        self.index = wrap(index)


class Memory(Special):
    def __init__(self, width, depth, init=None, name=None):
        Special.__init__(self)
        self.width = width
        self.depth = depth
        self.ports = []
        self.init = init
        self.name_override = get_obj_var_name(name, "mem")

    def __getitem__(self, index):
        # simulation only
        return _MemoryLocation(self, index)

    def get_port(self,
      write_capable=False,
      read_capable=True, async_read=False, has_re=False,
      we_granularity=0, mode=WRITE_FIRST,
      clock_domain="sys"):
        if we_granularity >= self.width:
            we_granularity = 0
        adr = Signal(max=self.depth)
        if read_capable:
            dat_r = Signal(self.width)
        else:
            dat_r = None
        if write_capable:
            if we_granularity:
                we = Signal(self.width//we_granularity)
            else:
                we = Signal()
            dat_w = Signal(self.width)
        else:
            we = None
            dat_w = None
        if read_capable and has_re:
            re = Signal()
        else:
            re = None
        mp = _MemoryPort(adr, dat_r, we, dat_w,
          async_read, re, we_granularity, mode,
          clock_domain)
        self.ports.append(mp)
        return mp

    @staticmethod
    def emit_verilog(memory, ns, add_data_file):
        r = ""
        def gn(e):
            if isinstance(e, Memory):
                return ns.get_name(e)
            else:
                try:
                    return verilog_printexpr(ns, e)[0]
                except TypeError:
                    # ClockSignal instances that were not lowered to their
                    # domain clock are resolved here through the namespace.
                    if isinstance(e, ClockSignal):
                        return ns.get_name(ns.clock_domains[e.cd].clk)
                    raise

        r += "reg [" + str(memory.width-1) + ":0] " \
            + gn(memory) \
            + "[0:" + str(memory.depth-1) + "];\n"

        # Every synchronous read port gets a read-data register. Write-first
        # forwarding is built into the same register, so no second storage
        # array and no extra pipeline stage (address register) is introduced.
        data_regs = {}
        for port in memory.ports:
            if port.dat_r is not None and not port.async_read:
                data_reg = Signal(name_override="memdat")
                r += "reg [" + str(memory.width-1) + ":0] " \
                    + gn(data_reg) + ";\n"
                data_regs[id(port)] = data_reg

        def same_clock(port_a, port_b):
            # ClockSignal instances are resolved to their domain's clock
            # before emission; compare the resolved clock names instead.
            return gn(port_a.clock) == gn(port_b.clock)

        # Precompute a loop index per granular write the block has to reason
        # about, so every integer used below is declared exactly once.
        block_integers = {}
        for wr_port in memory.ports:
            if wr_port.we is None or not wr_port.we_granularity:
                continue
            # Index used by the write port's own store loop.
            block_integers[(id(wr_port), id(wr_port))] = \
                Signal(name_override="we_index")
            # One index per write-first read port that forwards this write.
            for rd_port in memory.ports:
                if rd_port is wr_port:
                    continue
                if rd_port.dat_r is not None and not rd_port.async_read \
                        and rd_port.mode == WRITE_FIRST \
                        and same_clock(rd_port, wr_port):
                    block_integers[(id(rd_port), id(wr_port))] = \
                        Signal(name_override="we_index")

        def emit_read(rd_port):
            data_reg = data_regs[id(rd_port)]
            default = gn(data_reg) + " <= " + gn(memory) \
                + "[" + gn(rd_port.adr) + "];\n"
            if rd_port.mode != WRITE_FIRST:
                if rd_port.mode == NO_CHANGE and rd_port.we is not None:
                    return "\tif (!" + gn(rd_port.we) + ")\n\t\t" + default
                return "\t" + default
            lines = "\t" + default
            for wr_port in memory.ports:
                if wr_port.we is None or not same_clock(rd_port, wr_port):
                    continue
                self_port = wr_port is rd_port
                if wr_port.we_granularity:
                    we_index = block_integers[(id(rd_port), id(wr_port))]
                    n = memory.width//wr_port.we_granularity
                    sl = "[" + gn(we_index) + " * " \
                        + str(wr_port.we_granularity) + " +: " \
                        + str(wr_port.we_granularity) + "]"
                    lines += "\t\tfor (" + gn(we_index) + " = 0; " \
                        + gn(we_index) + " < " + str(n) + "; " \
                        + gn(we_index) + " = " + gn(we_index) + " + 1)\n"
                    guard = gn(wr_port.we) + "[" + gn(we_index) + "]"
                    if not self_port:
                        guard += " && " + gn(rd_port.adr) + " == " \
                            + gn(wr_port.adr)
                    lines += "\t\t\tif (" + guard + ")\n"
                    lines += "\t\t\t\t" + gn(data_reg) + sl + " <= " \
                        + gn(wr_port.dat_w) + sl + ";\n"
                else:
                    guard = gn(wr_port.we)
                    if not self_port:
                        guard += " && " + gn(rd_port.adr) + " == " \
                            + gn(wr_port.adr)
                    lines += "\t\tif (" + guard + ")\n"
                    lines += "\t\t\t" + gn(data_reg) + " <= " \
                        + gn(wr_port.dat_w) + ";\n"
            return lines

        for port in memory.ports:
            write_block = Signal(name_override="mem_write_block")
            r += "always @(posedge " + gn(port.clock) + ") begin : " + gn(write_block) + "\n"
            for (rd_id, wr_id), we_index in block_integers.items():
                if rd_id == id(port):
                    r += "\tinteger " + gn(we_index) + ";\n"
            if port.we is not None:
                if port.we_granularity:
                    we_index = block_integers[(id(port), id(port))]
                    n = memory.width//port.we_granularity
                    sl = "[" + gn(we_index) + " * " + str(port.we_granularity) + " +: " + str(port.we_granularity) + "]"
                    r += "\tfor (" + gn(we_index) + " = 0; " + gn(we_index) + " < " + str(n) + "; " + gn(we_index) + " = " + gn(we_index) + " + 1)\n"
                    r += "\t\tif (" + gn(port.we) + "[" + gn(we_index) + "])\n"
                    r += "\t\t\t" + gn(memory) + "[" + gn(port.adr) + "]" + sl + " <= " + gn(port.dat_w) + sl + ";\n"
                else:
                    r += "\tif (" + gn(port.we) + ")\n"
                    r += "\t\t" + gn(memory) + "[" + gn(port.adr) + "] <= " + gn(port.dat_w) + ";\n"
            if port.dat_r is not None and not port.async_read:
                rd = emit_read(port)
                if port.re is not None:
                    r += "\tif (" + gn(port.re) + ")\n"
                    r += rd.replace("\n", "\n\t").rstrip("\t")
                else:
                    r += rd
            r += "end\n\n"

        for port in memory.ports:
            if port.dat_r is None:
                continue

            if port.async_read:
                r += "assign " + gn(port.dat_r) + " = " + gn(memory) + "[" + gn(port.adr) + "];\n"
            else:
                r += "assign " + gn(port.dat_r) + " = " + gn(data_regs[id(port)]) + ";\n"
        r += "\n"

        if memory.init is not None:
            content = ""
            formatter = "{:0" + str(int(memory.width / 4)) + "X}\n"
            for d in memory.init:
                content += formatter.format(d)
            memory_filename = add_data_file(gn(memory) + ".init", content)

            r += "initial begin\n"
            r += "\t$readmemh(\"" + memory_filename + "\", " + gn(memory) + ");\n"
            r += "end\n\n"

        return r
