"""
**Module:** `lean_interact.interface`

This module provides the base classes and data models for interacting with the Lean REPL (Read-Eval-Print Loop).
It defines the request and response structures used for sending commands to the Lean server and receiving results.
These are aligned with the [Lean REPL's API](https://github.com/leanprover-community/repl/blob/8cca59562eabefce8494fb4600c4bbfa1c3b335b/REPL/JSON.lean).
"""

from collections import deque
from enum import Enum
from typing import Annotated, Generator, Literal

from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import Self


class REPLBaseModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow", populate_by_name=True)

    def __repr__(self) -> str:
        """Return string representation showing only set attributes."""
        attrs = []
        for name in self.__pydantic_fields_set__:
            attrs.append(f"{name}={getattr(self, name)!r}")
        return f"{self.__class__.__name__}({', '.join(attrs)})"

    def __str__(self) -> str:
        """Return simplified string showing only set attributes."""
        return self.__repr__()


# Request


class BaseREPLQuery(REPLBaseModel):
    """Base class for all Lean requests."""


Name = list[str]

DataValue = bool | int | str | Name

Options = list[tuple[Name, DataValue]]


class InfoTreeOptions(str, Enum):
    """Options for InfoTree detail levels."""

    full = "full"
    """No filtering: include the entire InfoTree (tactic information, term / elaboration information, messages, goal states, traces, etc.)."""

    tactics = "tactics"
    """Keep only the nodes produced by tactics. Drops unrelated term / elaboration / non-tactic bookkeeping nodes."""

    original = "original"
    """First keep the tactic-related nodes, then further restrict to the "original" sub‑parts of those tactic nodes (i.e. non-synthetic nodes)."""

    substantive = "substantive"
    """Keep only the substantive content coming from tactic nodes, removing nodes that are merely a tactic combinator (e.g. `by`, `;`, multiline, parentheses)."""


class CommandOptions(REPLBaseModel):
    """Common options for `Command` and `FileCommand`."""

    all_tactics: Annotated[bool | None, Field(alias="allTactics")] = None
    """If true, return all tactics used in the command with their associated information."""

    declarations: bool | None = None
    """If true, return detailed information about declarations in the command."""

    root_goals: Annotated[bool | None, Field(alias="rootGoals")] = None
    """If true, return root goals, i.e. initial goals of all declarations in the command, even if they already have a proof."""

    infotree: InfoTreeOptions | str | None = None
    """Return syntax information. Should be "full", "tactics", "original", or "substantive". Anything else is ignored."""

    incrementality: bool | None = None
    """If true, enable incremental optimization for the command."""

    set_options: Annotated[Options | None, Field(alias="setOptions")] = None
    """Options to be set before executing the command (i.e. `set_option` commands in Lean)."""


class Command(BaseREPLQuery, CommandOptions):
    """Command to be executed in the REPL."""

    cmd: Annotated[str, Field(min_length=1)]
    """The command to be executed."""

    env: int | None = None
    """The environment to be used. If `env = None`, starts a new session (in which you can use `import`).
       If `env` is set, the command is executed in the given environment.
    """


class FileCommand(BaseREPLQuery, CommandOptions):
    """Command for file operations in the REPL."""

    path: Annotated[str, Field(min_length=1)]
    """The path of the file to be operated on."""

    env: int | None = None
    """The environment to be used. If `env = None`, starts a new session (in which you can use `import`).
       If `env` is set, the command is executed in the given environment.
    """


class ProofStep(BaseREPLQuery):
    """Proof step in the REPL."""

    proof_state: Annotated[int, Field(alias="proofState")]
    """The proof state to start from."""

    tactic: Annotated[str, Field(min_length=1)]
    """The tactic to be applied."""


class PickleEnvironment(BaseREPLQuery):
    """Environment for pickling in the REPL."""

    env: int
    """The environment to be pickled."""

    pickle_to: Annotated[str, Field(min_length=1, alias="pickleTo")]
    """The path to save the pickle file."""


class UnpickleEnvironment(BaseREPLQuery):
    """Environment for unpickling in the REPL."""

    unpickle_env_from: Annotated[str, Field(min_length=1, alias="unpickleEnvFrom")]
    """The path to the pickle file."""


class PickleProofState(BaseREPLQuery):
    """Proof state for pickling in the REPL."""

    proof_state: Annotated[int, Field(alias="proofState")]
    """The proof state to be pickled."""

    pickle_to: Annotated[str, Field(min_length=1, alias="pickleTo")]
    """The path to save the pickle file."""


class UnpickleProofState(BaseREPLQuery):
    """Environment for unpickling in the REPL."""

    unpickle_proof_state_from: Annotated[str, Field(min_length=1, alias="unpickleProofStateFrom")]
    """The path to the pickle file containing the proof state to be unpickled."""

    env: int | None = None
    """The environment to be used as a context for unpickling."""


# Intermediate classes


class Pos(REPLBaseModel):
    """Position in the Lean code."""

    line: int
    """The line number of the position."""

    column: int
    """The column number of the position."""

    def __le__(self, other: "Pos") -> bool:
        if self.line < other.line:
            return True
        if self.line == other.line:
            return self.column <= other.column
        return False

    def __lt__(self, other: "Pos") -> bool:
        return self <= other and not self == other


class Message(REPLBaseModel):
    """Message in the REPL."""

    start_pos: Annotated[Pos, Field(alias="pos")]
    """The starting position of the message."""

    end_pos: Annotated[Pos | None, Field(alias="endPos")] = None
    """The ending position of the message."""

    severity: Literal["error", "warning", "info", "trace"]
    """The severity of the message. Possible values: `error`, `warning`, `info`, `trace`."""

    data: str
    """The data associated with the message."""


class Sorry(REPLBaseModel):
    """Sorry message in the REPL."""

    start_pos: Annotated[Pos | None, Field(alias="pos")] = None
    """The starting position of the sorry message."""

    end_pos: Annotated[Pos | None, Field(alias="endPos")] = None
    """The ending position of the sorry message."""

    goal: str
    """The proof goal at the sorry location."""

    proof_state: Annotated[int | None, Field(alias="proofState")] = None
    """The proof state associated to the sorry."""


class Tactic(REPLBaseModel):
    """Tactic in the REPL."""

    start_pos: Annotated[Pos, Field(alias="pos")]
    """The starting position of the tactic."""

    end_pos: Annotated[Pos, Field(alias="endPos")]
    """The ending position of the tactic."""

    goals: str
    """The goals associated with the tactic."""

    tactic: str
    """The applied tactic."""

    proof_state: Annotated[int | None, Field(alias="proofState")] = None
    """The proof state associated with the tactic."""

    used_constants: Annotated[list[str], Field(default_factory=list, alias="usedConstants")]
    """The constants used in the tactic."""


def message_intersects_code(msg: Message | Sorry, start_pos: Pos | None, end_pos: Pos | None) -> bool:
    res = True
    if start_pos is not None and msg.end_pos is not None:
        res = res and msg.end_pos.line >= start_pos.line
    if end_pos is not None and msg.start_pos is not None:
        res = res and msg.start_pos.line <= end_pos.line
    return res


class Range(REPLBaseModel):
    """Range of a Syntax object."""

    synthetic: bool
    """Whether the syntax is synthetic or not."""

    start: Pos
    """The starting position of the syntax."""

    finish: Pos
    """The ending position of the syntax."""

    def __eq__(self, other):
        return self.start == other.start and self.finish == other.finish


class Syntax(REPLBaseModel):
    """Lean Syntax object."""

    pp: str | None
    """The pretty-printed string of the syntax."""

    range: Range
    """The range of the syntax."""

    kind: str
    """The kind of the syntax.."""

    arg_kinds: list[str] = Field(default_factory=list, alias="argKinds")
    """The kinds of the arguments of the syntax."""


class BaseNode(REPLBaseModel):
    """Base for the nodes of the InfoTree."""

    stx: Syntax
    """The syntax object of the node."""


class TacticNode(BaseNode):
    """A tactic node of the InfoTree."""

    name: str | None
    """The name of the tactic, if available."""

    goals_before: list[str] = Field(default_factory=list, alias="goalsBefore")
    """Goals before tactic application."""

    goals_after: list[str] = Field(default_factory=list, alias="goalsAfter")
    """Goals after tactic application."""


class CommandNode(BaseNode):
    """A command node of the InfoTree."""

    elaborator: str
    """The elaborator used to elaborate the command."""


class TermNode(BaseNode):
    """A term node of the InfoTree."""

    is_binder: bool = Field(alias="isBinder")
    """Whether the node is a binder or not."""

    expr: str
    """The expression string of the term node."""

    expected_type: str | None = Field(default=None, alias="expectedType")
    """The expected type of the term node, if available."""

    elaborator: str | None
    """The elaborator used for the term node, if available."""


Node = TacticNode | CommandNode | TermNode | None
"""A node of the InfoTree, which can be a TacticNode, CommandNode, TermNode, or None."""


class InfoTree(REPLBaseModel):
    """An InfoTree representation of the Lean code."""

    node: Node
    """The root node of the InfoTree, which can be a TacticNode, CommandNode, TermNode, or None."""

    kind: Literal[
        "TacticInfo",
        "TermInfo",
        "PartialTermInfo",
        "CommandInfo",
        "MacroExpansionInfo",
        "OptionInfo",
        "FieldInfo",
        "CompletionInfo",
        "UserWidgetInfo",
        "CustomInfo",
        "FVarAliasInfo",
        "FieldRedeclInfo",
        "ChoiceInfo",
        "DelabTermInfo",
    ]
    """The kind of the InfoTree."""

    children: list[Self] = Field(default_factory=list)
    """Children of the InfoTree, which are also InfoTrees."""

    def dfs_walk(self) -> Generator[Self, None, None]:
        """
        Walk the InfoTree using Depth-First-Search.

        Returns:
            Yields the subsequent InfoTree.
        """
        # Had to do this iteratively, because recursively is slow and exceeds recursion depth
        stack = deque([self])

        while stack:
            first = stack.popleft()
            yield first
            stack.extendleft(first.children)

    def leaves(self) -> Generator[Self, None, None]:
        """
        Get the InfoTree leaves of the Depth-First-Search

        Returns:
            Yield the leaves of the InfoTree.
        """
        for tree in self.dfs_walk():
            if not tree.children:
                yield tree

    def commands(self) -> Generator[Self, None, None]:
        """
        Get all InfoTrees that represent commands

        Returns:
            Yields the command nodes of the InfoTree.
        """
        for tree in self.dfs_walk():
            if tree.kind != "CommandInfo":
                continue
            assert isinstance(tree.node, CommandNode)
            yield tree

    def variables(self) -> Generator[Self, None, None]:
        """
        Get children corresponding to variable expressions.

        Returns:
            Yields the variable nodes of the InfoTree.
        """
        for tree in self.commands():
            if tree.node.elaborator != "Lean.Elab.Command.elabVariable":  # type: ignore
                continue
            yield tree

    def theorems(self) -> Generator[Self, None, None]:
        """
        Get children corresponding to theorems (including lemmas).

        Returns:
             Yields the theorems of the InfoTree.
        """
        for tree in self.commands():
            if tree.node.stx.kind != "Lean.Parser.Command.declaration":  # type: ignore
                continue
            if tree.node.stx.arg_kinds[-1] != "Lean.Parser.Command.theorem":  # type: ignore
                continue
            yield tree

    def docs(self) -> Generator[Self, None, None]:
        """
        Get children corresponding to DocStrings.

        Returns:
             Yields the InfoTree nodes representing Docstrings.
        """
        for tree in self.commands():
            if tree.node.elaborator != "Lean.Elab.Command.elabModuleDoc":  # type: ignore
                continue
            yield tree

    def namespaces(self) -> Generator[Self, None, None]:
        """
        Get children corresponding to namespaces.

        Returns:
             Yields the InfoTree nodes for namespaces.
        """
        for tree in self.commands():
            if tree.node.elaborator != "Lean.Elab.Command.elabNamespace":  # type: ignore
                continue
            yield tree

    def pp_up_to(self, end_pos: Pos) -> str:
        """
        Get the pretty-printed string of the InfoTree up to a given position.
        """
        if self.node is None:
            raise ValueError("InfoTree node is None, cannot pretty-print!")
        if end_pos > self.node.stx.range.finish or end_pos < self.node.stx.range.start:
            raise ValueError("end_pos has to be in bounds!")
        if self.node.stx.pp is None:
            raise ValueError("InfoTree node has no pretty-printed string!")
        lines = self.node.stx.pp.splitlines(keepends=True)
        result = []
        for line_idx in range(end_pos.line + 1 - self.node.stx.range.start.line):
            line = lines[line_idx]
            if line_idx == end_pos.line - self.node.stx.range.start.line:
                line = line[: end_pos.column]
            result.append(line)
        return "".join(result)

    def theorem_for_sorry(self, sorry: Sorry) -> Self | None:
        """
        Get the theorem InfoTree for a given sorry, if found in this tree.

        Args:
            sorry: The sorry to search a theorem for

        Returns:
            The found InfoTree, if found, else None
        """
        found = None
        for tree in self.theorems():
            thm_range = tree.node.stx.range  # type: ignore
            # Sorry inside
            if sorry.start_pos is None or sorry.end_pos is None:
                continue
            if sorry.start_pos < thm_range.start or sorry.end_pos > thm_range.finish:
                continue
            assert found is None
            found = tree
        return found


class DocString(REPLBaseModel):
    content: str
    range: Range


class DeclModifiers(REPLBaseModel):
    doc_string: Annotated[DocString | None, Field(default=None, alias="docString")]
    visibility: Literal["regular", "private", "protected", "public"] = "regular"
    compute_kind: Annotated[Literal["regular", "meta", "noncomputable"], Field(default="regular", alias="computeKind")]
    rec_kind: Annotated[Literal["default", "partial", "nonrec"], Field(default="default", alias="recKind")]
    is_protected: Annotated[bool, Field(default=False, alias="isProtected")]
    is_unsafe: Annotated[bool, Field(default=False, alias="isUnsafe")]
    attributes: list[str] = Field(default_factory=list)


class DeclSignature(REPLBaseModel):
    pp: str
    constants: list[str]
    range: Range


class BinderView(REPLBaseModel):
    id: str
    type: str
    binderInfo: str


class DeclBinders(REPLBaseModel):
    pp: str
    groups: list[str]
    map: list[BinderView]
    range: Range


class DeclType(REPLBaseModel):
    pp: str
    constants: list[str]
    range: Range


class DeclValue(REPLBaseModel):
    pp: str
    constants: list[str]
    range: Range


class OpenDecl(REPLBaseModel):
    simple: dict[str, str | list[str]] | None = None
    rename: dict[str, str] | None = None


class ScopeInfo(REPLBaseModel):
    var_decls: Annotated[list[str], Field(default_factory=list, alias="varDecls")]
    include_vars: Annotated[list[str], Field(default_factory=list, alias="includeVars")]
    omit_vars: Annotated[list[str], Field(default_factory=list, alias="omitVars")]
    level_names: Annotated[list[str], Field(default_factory=list, alias="levelNames")]
    curr_namespace: Annotated[str, Field(alias="currNamespace")]
    open_decl: Annotated[list[OpenDecl], Field(default_factory=list, alias="openDecl")]


class DeclarationInfo(REPLBaseModel):
    pp: str
    range: Range
    scope: ScopeInfo
    name: str
    full_name: Annotated[str, Field(alias="fullName")]
    kind: str
    modifiers: DeclModifiers
    signature: DeclSignature
    binders: DeclBinders | None = None
    type: DeclType | None = None
    value: DeclValue | None = None


class GapLocation(REPLBaseModel):
    """Localization of a single proof obligation (a gap, i.e. a `sorry`).

    A gap always points back to the declaration that actually owns it, even when
    several gaps share the same source range (e.g. goals produced by a `<;>`
    combinator or a macro expansion) or when the goal has no independently
    editable range of its own.
    """

    declaration: str
    """Full name of the declaration owning the gap."""

    declaration_range: Range
    """Source range of the owning declaration."""

    start_pos: Pos
    """Start position reported for the gap."""

    end_pos: Pos
    """End position reported for the gap."""

    goal: str
    """The proof goal that remains open at the gap."""

    proof_state: int | None = None
    """Proof state recorded at the gap, when available."""

    ambiguous: bool = False
    """`True` when several gaps share the exact same source position.

    In that case the position alone cannot identify a unique gap: callers must
    disambiguate using `goal` / `proof_state`."""

    synthetic: bool = False
    """`True` when the gap has no independently editable source range.

    This happens for goals generated inside a macro expansion: several goals can
    then collapse onto the macro invocation range."""


def _range_contains(outer: Range, start_pos: Pos, end_pos: Pos) -> bool:
    return outer.start <= start_pos and end_pos <= outer.finish


def _user_declarations(declarations: list[DeclarationInfo]) -> list[DeclarationInfo]:
    """Filter out synthetic auxiliary declarations created by the elaborator.

    Macro definitions generate auxiliary `macro_rules` / `_aux_` declarations that
    share the macro's range. They never contain user-facing gaps and would make
    range containment ambiguous, so they are excluded.
    """
    return [decl for decl in declarations if not decl.range.synthetic]


def declaration_for_position(
    declarations: list[DeclarationInfo], start_pos: Pos, end_pos: Pos | None = None
) -> DeclarationInfo | None:
    """Return the user declaration whose range contains the given position.

    Args:
        declarations: Declarations returned by the REPL for the same code.
        start_pos: Start of the located fragment.
        end_pos: End of the located fragment. Defaults to `start_pos`.

    Returns:
        The innermost matching declaration, or `None` when no declaration
        contains the position (e.g. a comment or code outside any declaration).
    """
    if end_pos is None:
        end_pos = start_pos
    candidates = [
        decl
        for decl in _user_declarations(declarations)
        if _range_contains(decl.range, start_pos, end_pos)
    ]
    if not candidates:
        return None
    # Nested declarations: keep the smallest enclosing range.
    return min(candidates, key=lambda decl: (decl.range.finish.line, decl.range.finish.column))


def _has_independent_sorry_range(
    infotrees: list[InfoTree] | None, start_pos: Pos, end_pos: Pos
) -> bool:
    """Check whether a gap position has a non-synthetic, independently editable range.

    A `sorry` written directly by the user produces either a non-synthetic
    `Lean.Parser.Term.sorry` term node or a non-synthetic
    `Lean.Parser.Tactic.tacticSorry` tactic node. Goals generated by a macro
    expansion inherit the macro invocation range and only appear as synthetic
    nodes, in which case there is no independent range to edit.
    """
    if infotrees is None:
        # No info tree available: assume the range is editable rather than
        # over-reporting synthetic gaps.
        return True
    editable_kinds = {"Lean.Parser.Term.sorry", "Lean.Parser.Tactic.tacticSorry"}
    for tree in infotrees:
        for node in tree.dfs_walk():
            if node.node is None or node.node.stx.kind not in editable_kinds:
                continue
            rng = node.node.stx.range
            if rng.start == start_pos and rng.finish == end_pos and not rng.synthetic:
                return True
    return False


# Response


class BaseREPLResponse(REPLBaseModel):
    """Base class for all Lean responses."""

    messages: list[Message] = Field(default_factory=list)
    """List of messages in the response."""

    sorries: list[Sorry] = Field(default_factory=list)
    """List of sorries found in the submitted code."""

    def __init__(self, **data):
        if self.__class__ == BaseREPLResponse:
            raise TypeError("BaseResponse cannot be instantiated directly")
        super().__init__(**data)

    def get_errors(self) -> list[Message]:
        """Return all error messages"""
        return [msg for msg in self.messages if msg.severity == "error"]

    def get_warnings(self) -> list[Message]:
        """Return all warning messages"""
        return [msg for msg in self.messages if msg.severity == "warning"]

    def has_errors(self) -> bool:
        """Check if response contains any error messages"""
        return any(msg.severity == "error" for msg in self.messages)

    def lean_code_is_valid(
        self,
        start_pos: Pos | None = None,
        end_pos: Pos | None = None,
        allow_sorry: bool = True,
    ) -> bool:
        """Check if the submitted code is valid Lean code."""
        # check only the messages intersecting the code
        errors = [
            message
            for message in self.messages
            if message_intersects_code(message, start_pos, end_pos) and message.severity == "error"
        ]
        sorries = [message for message in self.sorries if message_intersects_code(message, start_pos, end_pos)] + [
            message
            for message in self.messages
            if message_intersects_code(message, start_pos, end_pos)
            and (message.data == "declaration uses 'sorry'" or message.data == "declaration uses `sorry`")
        ]
        return not errors and (allow_sorry or not sorries)


class CommandResponse(BaseREPLResponse):
    """Response to a command in the REPL."""

    env: int
    """The new environment state after running the code in the command."""

    tactics: list[Tactic] = Field(default_factory=list)
    """List of tactics in the code. Returned only if `all_tactics` is true."""

    declarations: list[DeclarationInfo] = Field(default_factory=list)
    """List of declarations in the code. Returned only if `declarations` is true."""

    infotree: list[InfoTree] | None = None
    """The infotree of the code. Returned only if `infotree` is true."""

    def locate_gap(
        self,
        start_pos: Pos,
        end_pos: Pos | None = None,
        *,
        region: Range | None = None,
    ) -> list[GapLocation]:
        """Locate the proof obligation(s) at a source position.

        Maps a gap position back to the declaration that actually owns it, using
        the declaration ranges returned by the REPL. This works for two short
        declarations on the same line, for notation/macro expansions that open
        several goals at one position, and for non-ASCII names or CRLF/LF line
        endings (the REPL reports normalized positions in all these cases).

        Args:
            start_pos: Start position of the gap to locate.
            end_pos: End position of the gap. Defaults to `start_pos`.
            region: Optional source region to restrict the search to. When set,
                only gaps intersecting this region are considered, so a query on
                a large file only touches the relevant declarations instead of
                walking the whole info tree.

        Returns:
            A list of `GapLocation`, one per proof obligation at the position.
            The list is empty for positions that do not generate a proof
            obligation (a comment, a completed proof, code outside any
            declaration). It contains several elements when the position is not
            unique: each carries the owning declaration, its goal and an
            `ambiguous` flag, so the caller can disambiguate instead of being
            silently sent to the wrong hole.
        """
        if end_pos is None:
            end_pos = start_pos

        position_counts: dict[tuple[int, int, int, int], int] = {}
        for sorry in self.sorries:
            if sorry.start_pos is None or sorry.end_pos is None:
                continue
            key = (
                sorry.start_pos.line,
                sorry.start_pos.column,
                sorry.end_pos.line,
                sorry.end_pos.column,
            )
            position_counts[key] = position_counts.get(key, 0) + 1

        locations: list[GapLocation] = []
        for sorry in self.sorries:
            if sorry.start_pos is None or sorry.end_pos is None:
                continue
            if not (sorry.start_pos == start_pos and sorry.end_pos == end_pos):
                continue
            if region is not None and not message_intersects_code(
                sorry, region.start, region.finish
            ):
                continue
            owner = declaration_for_position(self.declarations, sorry.start_pos, sorry.end_pos)
            if owner is None:
                # A goal with no enclosing user declaration: keep the evidence
                # but report it without inventing an owner.
                continue
            key = (
                sorry.start_pos.line,
                sorry.start_pos.column,
                sorry.end_pos.line,
                sorry.end_pos.column,
            )
            locations.append(
                GapLocation(
                    declaration=owner.full_name,
                    declaration_range=owner.range,
                    start_pos=sorry.start_pos,
                    end_pos=sorry.end_pos,
                    goal=sorry.goal,
                    proof_state=sorry.proof_state,
                    ambiguous=position_counts[key] > 1,
                    synthetic=not _has_independent_sorry_range(
                        self.infotree, sorry.start_pos, sorry.end_pos
                    ),
                )
            )
        return locations

    def gaps(self, *, region: Range | None = None) -> list[GapLocation]:
        """Localize every proof obligation in the response.

        Args:
            region: Optional region to restrict the search to. Gaps outside the
                region are skipped, which keeps region queries on large files
                cheap.

        Returns:
            One `GapLocation` per reported `sorry`, each attached to its owning
            declaration.
        """
        locations: list[GapLocation] = []
        seen: set[tuple[int, int, int, int, int | None]] = set()
        position_counts: dict[tuple[int, int, int, int], int] = {}
        for sorry in self.sorries:
            if sorry.start_pos is None or sorry.end_pos is None:
                continue
            key = (
                sorry.start_pos.line,
                sorry.start_pos.column,
                sorry.end_pos.line,
                sorry.end_pos.column,
            )
            position_counts[key] = position_counts.get(key, 0) + 1

        relevant = []
        for sorry in self.sorries:
            if sorry.start_pos is None or sorry.end_pos is None:
                continue
            if region is not None and not message_intersects_code(
                sorry, region.start, region.finish
            ):
                continue
            relevant.append(sorry)

        for sorry in relevant:
            owner = declaration_for_position(self.declarations, sorry.start_pos, sorry.end_pos)
            if owner is None:
                continue
            key = (
                sorry.start_pos.line,
                sorry.start_pos.column,
                sorry.end_pos.line,
                sorry.end_pos.column,
            )
            dedup_key = key + (sorry.proof_state,)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            locations.append(
                GapLocation(
                    declaration=owner.full_name,
                    declaration_range=owner.range,
                    start_pos=sorry.start_pos,
                    end_pos=sorry.end_pos,
                    goal=sorry.goal,
                    proof_state=sorry.proof_state,
                    ambiguous=position_counts[key] > 1,
                    synthetic=not _has_independent_sorry_range(
                        self.infotree, sorry.start_pos, sorry.end_pos
                    ),
                )
            )
        return locations


class ProofStepResponse(BaseREPLResponse):
    """Response to a proof step in the REPL."""

    proof_status: Annotated[str, Field(alias="proofStatus")]
    """The proof status of the whole proof. Possible values: `Completed`, `Incomplete`, `Error`.
    It may contain additional information, e.g. `Incomplete: contains sorry`."""

    proof_state: Annotated[int, Field(alias="proofState")]
    """The proof state after the proof step."""

    goals: list[str] = Field(default_factory=list)
    """List of goals after the proof step."""

    traces: list[str] = Field(default_factory=list)
    """List of traces in the proof step."""


class LeanError(REPLBaseModel):
    """Represents an error in the Lean REPL."""

    message: str = ""
    """The error message."""
