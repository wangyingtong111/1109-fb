from __future__ import annotations

import typing as t

from sqlglot import exp

# One recorded argument mutation: (node, arg_key, value before the mutation).
JournalEntry = tuple[exp.Expr, str, t.Any]


class Journal(list[t.Any]):
    """A journal of recorded expression argument mutations."""

    def record(self, node: exp.Expr, arg_key: str) -> None:
        record(self, node, arg_key)

    def checkpoint(self) -> Checkpoint:
        return checkpoint(self)

    def revert(self, start: Checkpoint | int = 0) -> Checkpoint:
        return revert(self, start)


class Checkpoint:
    """A named position in a journal that can be passed to `revert`.

    A checkpoint marks changes already present in the journal as committed and
    owns the entries recorded while it remains the newest open checkpoint.
    Reverting it restores only those entries; completed sibling scopes are left alone.
    """

    __slots__ = ("journal", "start", "reverted", "restored", "entries")

    def __init__(self, journal: Journal, start: int) -> None:
        self.journal = journal
        self.start = start
        self.reverted = False
        self.restored = 0
        self.entries: list[JournalEntry] = []

    @property
    def index(self) -> int:
        return self.start

    def __int__(self) -> int:
        return self.start

    def __index__(self) -> int:
        return self.start

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Checkpoint):
            return self.journal is other.journal and self.start == other.start
        if isinstance(other, int):
            return self.start == other
        return NotImplemented

    def __repr__(self) -> str:
        return f"Checkpoint(start={self.start}, reverted={self.reverted}, restored={self.restored})"

    def revert(self) -> Checkpoint:
        return revert(self.journal, self)

    def __enter__(self) -> Checkpoint:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        if exc_type is not None:
            self.revert()


def checkpoint(journal: Journal) -> Checkpoint:
    """Marks the current end of `journal` as a checkpoint for a later `revert`.

    Changes recorded before the checkpoint are left in place, so an inner attempt
    can be rolled back without undoing already accepted outer work. Records made
    after this checkpoint, but before another one is established, belong to it.
    """
    checkpoint = Checkpoint(journal, len(journal))
    journal.append(checkpoint)
    return checkpoint


def _current_checkpoint(journal: Journal) -> Checkpoint | None:
    for entry in reversed(journal):
        if isinstance(entry, Checkpoint):
            return entry
    return None


def _append(
    journal: Journal,
    checkpoint: Checkpoint | None,
    node: exp.Expr,
    arg_key: str,
    value: t.Any,
) -> None:
    entry = (node, arg_key, value)
    journal.append(entry)
    if checkpoint is not None:
        checkpoint.entries.append(entry)


def record(journal: Journal, node: exp.Expr, arg_key: str) -> None:
    """Records the current value of `node.args[arg_key]` so `revert` can restore it.

    Must be called before the argument is mutated. List values are copied shallowly,
    so the caller may freely mutate or replace the list afterwards. The arguments of
    expressions nested under the recorded value are captured as well, so replacing a
    child expression can also be reverted. This only records the selected argument's
    subtree; unrelated arguments of `node` are left alone.
    """
    value = node.args.get(arg_key)
    checkpoint = _current_checkpoint(journal)
    _append(journal, checkpoint, node, arg_key, list(value) if type(value) is list else value)
    _record_descendants(journal, _expressions(value), checkpoint)


def _expressions(value: t.Any) -> list[exp.Expr]:
    if isinstance(value, exp.Expr):
        return [value]
    if type(value) is list:
        return [item for item in value if isinstance(item, exp.Expr)]
    return []


def _record_descendants(
    journal: Journal, roots: list[exp.Expr], checkpoint: Checkpoint | None
) -> None:
    """Records every argument in the subtrees rooted at `roots`, parents first."""
    seen: set[int] = set()
    pending = list(reversed(roots))

    while pending:
        node = pending.pop()
        node_id = id(node)
        if node_id in seen:
            continue

        seen.add(node_id)
        children: list[exp.Expr] = []
        for key, value in node.args.items():
            _append(
                journal, checkpoint, node, key, list(value) if type(value) is list else value
            )
            children.extend(_expressions(value))

        pending.extend(reversed(children))


def _detach(value: t.Any) -> None:
    """Detach expressions that are about to be replaced in their parent argument."""
    for expression in _expressions(value):
        expression.parent = None
        expression.arg_key = None
        expression.index = None


def revert(journal: Journal, start: Checkpoint | int = 0) -> Checkpoint:
    """Restores every argument recorded from `start` onwards, newest first, and drops those entries.

    `set` reattaches the restored expressions (their `parent`, `arg_key` and `index`),
    so rules that detach, reorder, or replace nodes leave the tree exactly as it was
    before the recorded change. Expressions discarded by a replacement are detached
    from their stale parent, so a failed attempt doesn't leave them reachable from the
    live tree.

    Passing a `Checkpoint` only reverts entries owned by that scope. An integer
    reverts every entry from that index onwards. The checkpoint is returned with
    its `reverted` flag set and `restored` entry count filled in.
    """
    checkpoint = start if isinstance(start, Checkpoint) else Checkpoint(journal, int(start))
    if checkpoint.journal is not journal:
        raise ValueError("Cannot revert a checkpoint that belongs to another journal")

    if isinstance(start, Checkpoint):
        if not any(entry is checkpoint for entry in journal):
            checkpoint.reverted = True
            checkpoint.restored = 0
            return checkpoint

        present = {id(entry) for entry in journal if not isinstance(entry, Checkpoint)}
        entries = [entry for entry in checkpoint.entries if id(entry) in present]
        owned = {id(entry) for entry in checkpoint.entries}
        journal[:] = [
            entry
            for entry in journal
            if entry is not checkpoint and id(entry) not in owned
        ]
    else:
        position = min(checkpoint.start, len(journal))
        entries = [
            entry for entry in journal[position:] if not isinstance(entry, Checkpoint)
        ]
        for entry in journal[position:]:
            if isinstance(entry, Checkpoint):
                entry.reverted = True
        del journal[position:]

    for node, arg_key, value in reversed(entries):
        _detach(node.args.get(arg_key))
        node.set(arg_key, value)

    checkpoint.reverted = True
    checkpoint.restored = len(entries)
    checkpoint.entries.clear()
    return checkpoint
