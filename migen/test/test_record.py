import unittest

from migen import *
from migen.genlib.record import *
from migen.fhdl.structure import _Operator
from migen.fhdl import verilog


def field_map(record):
    return {path: signal for path, signal, direction in record.iter_flat_paths()}


def assign_pairs(statements):
    return {(id(stmt.l), id(stmt.r)) for stmt in statements}


def or_leaves(value):
    if isinstance(value, _Operator) and value.op == "|":
        return {leaf for operand in value.operands for leaf in or_leaves(operand)}
    return {id(value)}


def board_layout(order):
    # Two board-level views of the same control/status lines; both
    # groups carry a field called "code" in opposite directions.
    groups = {
        "ctrl": [("code", 8, DIR_M_TO_S), ("stb", 1, DIR_M_TO_S)],
        "stat": [("code", 8, DIR_S_TO_M), ("ack", 1, DIR_S_TO_M)],
    }
    return [(name, groups[name]) for name in order]


class ConnectCase(unittest.TestCase):
    def test_reorder_keeps_connections(self):
        master = Record(board_layout(["ctrl", "stat"]))
        slave = Record(board_layout(["stat", "ctrl"]))
        m, s = field_map(master), field_map(slave)
        pairs = assign_pairs(master.connect(slave))
        self.assertIn((id(s["ctrl/code"]), id(m["ctrl/code"])), pairs)
        self.assertIn((id(s["ctrl/stb"]), id(m["ctrl/stb"])), pairs)
        self.assertIn((id(m["stat/code"]), id(s["stat/code"])), pairs)
        self.assertIn((id(m["stat/ack"]), id(s["stat/ack"])), pairs)
        self.assertEqual(len(pairs), 4)

    def test_connect_flat_reorder_keeps_connections(self):
        master = Record(board_layout(["ctrl", "stat"]))
        slave = Record(board_layout(["stat", "ctrl"]))
        m, s = field_map(master), field_map(slave)
        pairs = assign_pairs(master.connect_flat(slave))
        self.assertIn((id(s["ctrl/code"]), id(m["ctrl/code"])), pairs)
        self.assertIn((id(m["stat/code"]), id(s["stat/code"])), pairs)
        self.assertEqual(len(pairs), 4)

    def test_both_directions_same_short_name(self):
        master = Record(board_layout(["ctrl", "stat"]))
        slave = Record(board_layout(["ctrl", "stat"]))
        m, s = field_map(master), field_map(slave)
        pairs = assign_pairs(master.connect(slave))
        # "code" exists in both directions under different groups; each
        # keeps its true connection position.
        self.assertIn((id(s["ctrl/code"]), id(m["ctrl/code"])), pairs)
        self.assertIn((id(m["stat/code"]), id(s["stat/code"])), pairs)

    def test_keep_full_path(self):
        layout = [("a", [("code", 8, DIR_M_TO_S)]),
                  ("b", [("code", 8, DIR_M_TO_S)])]
        master, slave = Record(layout), Record(layout)
        m, s = field_map(master), field_map(slave)
        stmts = master.connect(slave, keep=["a/code"])
        self.assertEqual(assign_pairs(stmts),
            {(id(s["a/code"]), id(m["a/code"]))})

    def test_keep_group_selects_subtree(self):
        layout = [("a", [("x", 8, DIR_M_TO_S), ("y", 8, DIR_M_TO_S)]),
                  ("b", [("x", 8, DIR_M_TO_S)])]
        master, slave = Record(layout), Record(layout)
        m, s = field_map(master), field_map(slave)
        pairs = assign_pairs(master.connect(slave, keep=["a"]))
        self.assertEqual(pairs, {
            (id(s["a/x"]), id(m["a/x"])),
            (id(s["a/y"]), id(m["a/y"])),
        })

    def test_short_name_not_filled_by_other_branch(self):
        layout = [("a", [("code", 8, DIR_M_TO_S)]),
                  ("b", [("code", 8, DIR_M_TO_S)])]
        master, slave = Record(layout), Record(layout)
        # "code" exists in two branches: a bare short name is ambiguous
        # and must not silently connect both.
        with self.assertRaises(ValueError):
            master.connect(slave, keep=["code"])
        with self.assertRaises(ValueError):
            master.connect(slave, omit=["code"])

    def test_unique_short_name_resolves(self):
        layout = [("a", [("code", 8, DIR_M_TO_S)]),
                  ("b", [("flags", 4, DIR_M_TO_S)])]
        master, slave = Record(layout), Record(layout)
        m, s = field_map(master), field_map(slave)
        pairs = assign_pairs(master.connect(slave, keep=["flags"]))
        self.assertEqual(pairs, {(id(s["b/flags"]), id(m["b/flags"]))})

    def test_unknown_selection_raises(self):
        layout = [("a", [("code", 8, DIR_M_TO_S)])]
        master, slave = Record(layout), Record(layout)
        with self.assertRaises(KeyError):
            master.connect(slave, keep=["nope"])
        with self.assertRaises(KeyError):
            master.connect(slave, omit=["nope"])

    def test_omit_prunes_only_own_group(self):
        # After one target group is pruned, the neighbor group's return
        # events must not be merged onto unrelated address lines.
        layout = [
            ("ret0", [("event", 1, DIR_S_TO_M)]),
            ("ret1", [("event", 1, DIR_S_TO_M)]),
            ("addr", [("line", 4, DIR_M_TO_S)]),
        ]
        master = Record(layout)
        slaves = [Record(layout), Record(layout)]
        m = field_map(master)
        s0, s1 = (field_map(slave) for slave in slaves)
        stmts = master.connect(*slaves, omit=["ret0"])
        self.assertEqual(len(stmts), 3)  # 1 merged return + 2 addr drives
        driven = {id(stmt.l) for stmt in stmts}
        self.assertNotIn(id(m["ret0/event"]), driven)
        self.assertNotIn(id(m["addr/line"]), driven)
        self.assertIn(id(m["ret1/event"]), driven)
        self.assertIn(id(s0["addr/line"]), driven)
        self.assertIn(id(s1["addr/line"]), driven)
        merge = [stmt for stmt in stmts if stmt.l is m["ret1/event"]][0]
        self.assertEqual(merge.r.op, "|")
        self.assertEqual({id(op) for op in merge.r.operands},
            {id(s0["ret1/event"]), id(s1["ret1/event"])})

    def test_s_to_m_merges_multiple_slaves(self):
        layout = [("ack", 1, DIR_S_TO_M), ("stb", 1, DIR_M_TO_S)]
        master = Record(layout)
        slaves = [Record(layout) for _ in range(3)]
        m = field_map(master)
        stmts = master.connect(*slaves)
        merge = [stmt for stmt in stmts if stmt.l is m["ack"]][0]
        self.assertEqual(or_leaves(merge.r),
            {id(field_map(slave)["ack"]) for slave in slaves})

    def test_direction_conflict_raises(self):
        master = Record([("grp", [("code", 8, DIR_M_TO_S)])])
        slave = Record([("grp", [("code", 8, DIR_S_TO_M)])])
        with self.assertRaises(ValueError):
            master.connect(slave)

    def test_width_mismatch_raises(self):
        master = Record([("grp", [("code", 8, DIR_M_TO_S)])])
        slave = Record([("grp", [("code", 16, DIR_M_TO_S)])])
        with self.assertRaises(ValueError):
            master.connect(slave)

    def test_missing_field_raises(self):
        master = Record([("a", [("code", 8, DIR_M_TO_S)]),
                         ("b", [("code", 8, DIR_M_TO_S)])])
        slave = Record([("a", [("code", 8, DIR_M_TO_S)])])
        with self.assertRaises(KeyError):
            master.connect(slave)
        # ... unless the missing branch is explicitly omitted
        stmts = master.connect(slave, omit=["b"])
        self.assertEqual(len(stmts), 1)

    def test_undirected_field_raises(self):
        master = Record([("code", 8)])
        slave = Record([("code", 8)])
        with self.assertRaises(TypeError):
            master.connect(slave)

    def test_anonymous_group_local_disable(self):
        layout = [("", [("code", 8, DIR_M_TO_S)]),
                  ("other", [("code", 8, DIR_M_TO_S)])]
        master, slave = Record(layout), Record(layout)
        m, s = field_map(master), field_map(slave)
        pairs = assign_pairs(master.connect(slave, omit=["other"]))
        self.assertEqual(pairs, {(id(s["/code"]), id(m["/code"]))})

    def test_hierarchy_depth_keeps_statement_budget(self):
        layout = [("leaf", 1, DIR_M_TO_S)]
        for depth in range(4):
            layout = [("lvl{}".format(depth), layout)]
        master = Record(layout)
        slaves = [Record(layout), Record(layout)]
        # one leaf field, fan-out of two: exactly two statements,
        # independent of hierarchy depth
        self.assertEqual(len(master.connect(*slaves)), 2)

    def test_synthesizes_with_reordered_ports(self):
        class TestBench(Module):
            def __init__(self):
                self.master = Record(board_layout(["ctrl", "stat"]))
                self.slave = Record(board_layout(["stat", "ctrl"]))
                self.comb += self.master.connect(self.slave)

        tb = TestBench()
        ios = set(tb.master.flatten()) | set(tb.slave.flatten())
        output = verilog.convert(tb, ios=ios).main_source
        self.assertIn("ctrl_code", output)
        self.assertIn("stat_code", output)


if __name__ == "__main__":
    unittest.main()
