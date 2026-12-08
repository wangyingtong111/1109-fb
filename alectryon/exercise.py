"""Annotate paired learner and reference views of a proof exercise.

The two views intentionally share their common prefix.  Only the reference view
runs the hidden continuation of the proof, so the learner's final goal state can
never inherit goals, labels, or outputs produced by executing the reference
solution.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

import re

from . import core
from .core import Driver, Fragment, Goal, Hypothesis, Message, Sentence, Text
from .core import RichFragment, RichSentence

STUDENT = "student"
REFERENCE = "reference"
LEARNER = STUDENT
SOLUTION = REFERENCE

VIEW_ALIASES = {
    "student": STUDENT,
    "learner": STUDENT,
    "learning": STUDENT,
    "trainee": STUDENT,
    "novice": STUDENT,
    "exercise": STUDENT,
    "practice": STUDENT,
    "reference": REFERENCE,
    "reference_view": REFERENCE,
    "complete_reference": REFERENCE,
    "full_reference": REFERENCE,
    "complete": REFERENCE,
    "solution": REFERENCE,
    "instructor": REFERENCE,
    "teacher": REFERENCE,
    "master": REFERENCE,
    "full": REFERENCE,
    "answer": REFERENCE,
}

DEFAULT_VIEWS = (STUDENT, REFERENCE)

DEFAULT_REFERENCE_START_MARKERS = (
    ".exercise-reference",
    ".exercise:solution",
    ".exercise-solution",
    ".reference",
    ".reference-start",
    ".reference:start",
    ".solution",
    ".solution-start",
    ".solution:start",
    ".hidden",
    ".hidden-start",
    ".hidden:start",
    ".exercise-start",
    ".exercise:start",
)

FALLBACK_REFERENCE_START_MARKERS = (".no-in", ".none")

DEFAULT_REFERENCE_END_MARKERS = (
    ".end",
    ".exercise-end",
    ".exercise:end",
    ".reference-end",
    ".reference:end",
    ".solution-end",
    ".solution:end",
    ".hidden-end",
    ".hidden:end",
)

@dataclass(frozen=True, init=False)
class Exercise:
    """A proof split into a learner-visible prefix and a hidden reference part.

    ``prefix`` ends where the learner is expected to take over.  ``reference``
    is the continuation that only the complete reference view executes.  Any
    code following the reference solution belongs in ``suffix``.

    >>> Exercise("Lemma t : True. Proof.", "exact I. Qed.").student
    'Lemma t : True. Proof.'
    >>> Exercise("Lemma t : True. Proof.", "exact I. Qed.").reference
    'exact I. Qed.'
    """

    prefix: str
    reference: str
    suffix: str = ""

    def __init__(self, prefix: Optional[str] = None, reference: Optional[str] = None,
                 suffix: str = "", *, common: Optional[str] = None,
                 student: Optional[str] = None, visible: Optional[str] = None,
                 hidden: Optional[str] = None, solution: Optional[str] = None,
                 answer: Optional[str] = None):
        if prefix is None:
            prefix = common if common is not None else student if student is not None else visible
        if reference is None:
            reference = hidden if hidden is not None else solution if solution is not None else answer
        if prefix is None or reference is None:
            raise TypeError("Exercise needs a prefix/common and a reference/hidden part")
        object.__setattr__(self, "prefix", prefix)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(self, "suffix", suffix)
        self.__post_init__()

    def __post_init__(self):
        for name in ("prefix", "reference", "suffix"):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"Exercise.{name} must be a string")

    @property
    def common(self) -> str:
        """Alias for the shared, learner-visible prefix."""
        return self.prefix

    @property
    def student(self) -> str:
        """The code visible to the learner (same as :attr:`prefix`)."""
        return self.prefix

    @property
    def learning(self) -> str:
        """Alias for the learner-visible code."""
        return self.prefix

    @property
    def visible(self) -> str:
        """Alias for the learner-visible code."""
        return self.prefix

    @property
    def solution(self) -> str:
        """Alias for the hidden reference continuation."""
        return self.reference

    @property
    def hidden(self) -> str:
        """Alias for the hidden reference continuation."""
        return self.reference

    @property
    def source(self) -> str:
        """Reassemble the original source string."""
        return self.prefix + self.reference + self.suffix

    @property
    def reference_source(self) -> str:
        """The code executed by the full reference view."""
        return self.prefix + self.reference + self.suffix

    @property
    def complete_reference(self) -> str:
        """Alias for the full reference source."""
        return self.reference_source

    def learner_script(self, proof: str, *, close: bool = True) -> str:
        """Insert a learner's `proof` into the original declaration.

        The returned script contains the common prefix, the submitted proof,
        and the common suffix.  It is suitable for an independent ``coqc``
        check.
        """
        sep = "" if self.prefix.endswith(("\n", " ", "\t")) else "\n"
        body = proof.rstrip()
        if close and not re.search(r"(?:^|\s)(?:Qed|Admitted|Abort)\.\s*$", body):
            body += "\nQed."
        tail = self.suffix
        return self.prefix + sep + body + ("" if tail.startswith("\n") else "\n") + tail

    @classmethod
    def from_parts(cls, prefix: str, reference: str, suffix: str = "") -> "Exercise":
        return cls(prefix, reference, suffix)

    @classmethod
    def of_parts(cls, prefix: str, reference: str, suffix: str = "") -> "Exercise":
        return cls(prefix, reference, suffix)

    @classmethod
    def from_source(
            cls, source: str, *,
            split_at: Optional[int] = None,
            reference_start: Optional[Union[int, str]] = None,
            reference_end: Optional[Union[int, str]] = None,
            start_markers: Optional[Iterable[str]] = None,
            end_markers: Optional[Iterable[str]] = None,
            allow_plain: bool = True) -> "Exercise":
        """Split one source string at explicit offsets or marker comments.

        Marker comments should normally occupy a line of their own; IO-style
        flags such as ``.no-in`` may also be attached inline.  By default the
        first marker in :data:`DEFAULT_REFERENCE_START_MARKERS` starts the
        hidden reference part, and the first marker in
        :data:`DEFAULT_REFERENCE_END_MARKERS` ends it.  The end marker is
        optional; without it the hidden part extends to the end of the source.
        With `allow_plain` (the default), a source without markers is treated
        as an ordinary exercise whose whole text is visible.

        >>> src = "Lemma t : True.\\n(* .solution *)\\nexact I.\\n(* .end *)\\n"
        >>> e = Exercise.from_source(src)
        >>> e.prefix, e.reference
        ('Lemma t : True.\\n', 'exact I.\\n')
        """
        if not isinstance(source, str):
            raise TypeError("Exercise source must be a string")

        start = split_at if split_at is not None else reference_start
        prefix_end = _resolve_offset(source, start, "reference start")
        inline_start = False
        if prefix_end is None:
            markers = tuple(start_markers or DEFAULT_REFERENCE_START_MARKERS)
            marker_span = _find_marker(source, markers)
            if marker_span is None:
                marker_span = _find_inline_marker(source, markers)
                inline_start = marker_span is not None
            if marker_span is None and start_markers is None:
                marker_span = _find_marker(source, FALLBACK_REFERENCE_START_MARKERS)
                if marker_span is None:
                    marker_span = _find_inline_marker(
                        source, FALLBACK_REFERENCE_START_MARKERS)
                    inline_start = marker_span is not None
            if marker_span is None:
                if allow_plain:
                    return cls(source, "")
                raise ValueError(
                    "Exercise source has no explicit split point and no reference marker. "
                    "Pass split_at/reference_start or add a marker such as (* .solution *).")
            prefix_end = marker_span[0]
            reference_beg = prefix_end if inline_start else _marker_line(source, *marker_span)
            if start_markers is None:
                markers = markers + FALLBACK_REFERENCE_START_MARKERS
        elif isinstance(start, str):
            reference_beg = _marker_line(source, prefix_end,
                                         _line_end(source, prefix_end))
        else:
            reference_beg = prefix_end

        end = reference_end
        suffix_beg = reference_beg
        if end is not None:
            reference_end_pos = _resolve_offset(source, end, "reference end")
            assert reference_end_pos is not None
            if isinstance(end, str):
                suffix_beg = _marker_line(source, reference_end_pos,
                                          _line_end(source, reference_end_pos))
            else:
                suffix_beg = reference_end_pos
        else:
            marker_span = _find_marker(source[reference_beg:],
                                       end_markers or DEFAULT_REFERENCE_END_MARKERS)
            if marker_span is None:
                reference_end_pos = suffix_beg = len(source)
            else:
                reference_end_pos = reference_beg + marker_span[0]
                suffix_beg = reference_beg + _marker_line(
                    source[reference_beg:], *marker_span)

        if reference_end_pos < reference_beg:
            raise ValueError("Exercise reference end precedes its start")

        prefix = source[:prefix_end]
        reference = source[reference_beg:reference_end_pos]
        if inline_start:
            reference = _strip_marker_comments(reference, markers)
        suffix = source[suffix_beg:]
        return cls(prefix, reference, suffix)

    @classmethod
    def split(cls, source: str, **kwargs: Any) -> "Exercise":
        return cls.from_source(source, **kwargs)

def _resolve_offset(source: str, where: Optional[Union[int, str]], name: str) -> Optional[int]:
    if where is None:
        return None
    if isinstance(where, int):
        if where < 0:
            where = len(source) + where
        if not 0 <= where <= len(source):
            raise ValueError(f"Exercise {name} offset out of range")
        return where
    if isinstance(where, str):
        pos = source.find(where)
        if pos < 0:
            raise ValueError(f"Exercise {name} marker not found: {where!r}")
        line_beg = source.rfind("\n", 0, pos) + 1
        line_end = source.find("\n", pos)
        if not source[line_beg:pos].strip() and (line_end < 0 or not source[pos + len(where):line_end].strip()):
            return line_beg
        return pos
    raise TypeError(f"Exercise {name} must be an offset or marker string")

def _line_end(source: str, start: int) -> int:
    newline = source.find("\n", start)
    return len(source) if newline < 0 else newline + 1

def _find_marker(source: str, markers: Iterable[str]) -> Optional[Tuple[int, int]]:
    best: Optional[Tuple[int, int]] = None
    for marker in markers:
        pat = re.compile(r"^[ \t]*[(][*]\s*" + re.escape(marker)
                         + r"\s*[*][)][ \t]*(?:\r?\n|[ \t]*\Z)",
                         re.MULTILINE)
        m = pat.search(source)
        if m is None:
            continue
        if best is None or m.start() < best[0]:
            best = (m.start(), m.end())
    return best

def _find_inline_marker(source: str, markers: Iterable[str]) -> Optional[Tuple[int, int]]:
    """Find an IO-style marker such as ``(* .no-in *)`` on an arbitrary line."""
    best: Optional[Tuple[int, int]] = None
    for marker in markers:
        pat = re.compile(r"[(][*]\s*" + re.escape(marker) + r"(?=\s|[*][)])")
        m = pat.search(source)
        if m is None:
            continue
        line_beg = source.rfind("\n", 0, m.start()) + 1
        line_end = _line_end(source, line_beg)
        if best is None or line_beg < best[0]:
            best = (line_beg, line_end)
    return best

def _strip_marker_comments(source: str, markers: Iterable[str]) -> str:
    for marker in markers:
        pat = re.compile(r"[(][*]\s*" + re.escape(marker) + r"\s*[*][)]")
        source = pat.sub("", source)
    return source

def _marker_line(source: str, start: int, end: int) -> int:
    """Return the offset of the line following a standalone marker."""
    if end > 0 and source[end - 1] == "\n":
        return end
    newline = source.find("\n", end)
    return len(source) if newline < 0 else newline + 1

@dataclass(frozen=True)
class SentenceState:
    """The visible state after one prover sentence."""
    sentence: str
    goals: Tuple[Goal, ...]
    messages: Tuple[Message, ...]

@dataclass
class ExerciseView:
    """One independently checkable annotation of an :class:`Exercise`.

    By default the common prefix shares its raw ``Sentence`` objects with the
    other view (the downstream sentences are unique to each view); this keeps
    memory usage proportional to the common definitions instead of duplicating
    them.  ``rich_fragments``, which carries the view-specific labels and
    annotations, is always built separately for each view.
    """

    name: str
    exercise: Exercise
    chunks: List[str]
    fragments: List[Fragment]
    _rich_fragments: Optional[List[RichFragment]] = field(default=None, init=False, repr=False)

    def __iter__(self) -> Iterator[Fragment]:
        return iter(self.fragments)

    def __len__(self) -> int:
        return len(self.fragments)

    def __getitem__(self, index):
        return self.fragments[index]

    @property
    def code(self) -> str:
        """Code executed by this view."""
        return "".join(self.chunks)

    @property
    def source(self) -> str:
        return self.code

    @property
    def sentences(self) -> List[Sentence]:
        return [fr for fr in self.fragments if isinstance(fr, Sentence)]

    @property
    def rich_fragments(self) -> List[RichFragment]:
        """The fragments after Alectryon's IO-annotation pass."""
        if self._rich_fragments is None:
            from .transforms import enrich_sentences
            self._rich_fragments = list(enrich_sentences(self.fragments))
        return self._rich_fragments

    @property
    def states(self) -> List[SentenceState]:
        """Visible state after each sentence, in execution order."""
        return [SentenceState(s.contents, tuple(s.goals), tuple(s.messages))
                for s in self.sentences]

    def goals(self, index: int = -1) -> List[Goal]:
        """Goals recorded after sentence `index` (the last sentence by default)."""
        sentences = self.sentences
        if not sentences:
            return []
        return list(sentences[index].goals)

    def state(self, index: int = -1) -> SentenceState:
        states = self.states
        if not states:
            raise ValueError(f"{self.name} view has no prover state")
        return states[index]

    @property
    def final_goals(self) -> List[Goal]:
        """Goals left after the last sentence executed by this view."""
        return self.goals(-1)

    @property
    def open_goals(self) -> List[Goal]:
        return self.final_goals

    def to_json(self) -> Any:
        """Serialize the view with Alectryon's JSON representation."""
        from .json import CacheState, PlainSerializer
        return PlainSerializer.encode(self.fragments, CacheState())

class ExerciseViews:
    """A mapping of view names to independently annotated :class:`ExerciseView` objects."""

    def __init__(self, exercise: Exercise, views: Mapping[str, ExerciseView]):
        self.exercise = exercise
        self.views: Dict[str, ExerciseView] = dict(views)

    def __getitem__(self, key: Union[str, int]) -> ExerciseView:
        if isinstance(key, int):
            return list(self.views.values())[key]
        return self.views[_canonical_view(key)]

    def __getattr__(self, name: str) -> ExerciseView:
        canonical = VIEW_ALIASES.get(name)
        if canonical is not None and canonical in self.views:
            return self.views[canonical]
        raise AttributeError(name)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and VIEW_ALIASES.get(key, key) in self.views

    def __iter__(self) -> Iterator[ExerciseView]:
        return iter(self.views.values())

    def __len__(self) -> int:
        return len(self.views)

    def keys(self):
        return self.views.keys()

    def values(self):
        return self.views.values()

    def items(self):
        return self.views.items()

    def get(self, key: str, default=None):
        try:
            return self[key]
        except (KeyError, ValueError):
            return default

    def to_dict(self) -> Dict[str, ExerciseView]:
        return dict(self.views)

    def to_json(self) -> Dict[str, Any]:
        return {name: view.to_json() for name, view in self.views.items()}

    @property
    def student(self) -> Optional[ExerciseView]:
        return self.views.get(STUDENT)

    @property
    def reference(self) -> Optional[ExerciseView]:
        return self.views.get(REFERENCE)

    @property
    def learner(self) -> ExerciseView:
        return self.student

    @property
    def learning(self) -> ExerciseView:
        return self.student

    @property
    def student_view(self) -> ExerciseView:
        return self.student

    @property
    def solution(self) -> ExerciseView:
        return self.reference

    @property
    def reference_view(self) -> ExerciseView:
        return self.reference

    @property
    def full_reference(self) -> ExerciseView:
        return self.reference

    @property
    def complete_reference(self) -> ExerciseView:
        return self.reference

    @property
    def student_fragments(self) -> List[Fragment]:
        return self.student.fragments

    @property
    def reference_fragments(self) -> List[Fragment]:
        return self.reference.fragments

    @property
    def student_goals(self) -> List[Goal]:
        return self.student.final_goals

    @property
    def reference_goals(self) -> List[Goal]:
        return self.reference.final_goals

    @property
    def student_rich_fragments(self) -> List[RichFragment]:
        return self.student.rich_fragments

    @property
    def reference_rich_fragments(self) -> List[RichFragment]:
        return self.reference.rich_fragments

def _canonical_view(name: str) -> str:
    if isinstance(name, bool):
        raise TypeError("View names must be strings")
    canonical = VIEW_ALIASES.get(name, name)
    if canonical not in (STUDENT, REFERENCE):
        raise ValueError(f"Unknown exercise view: {name!r}")
    return canonical

def _normalize_views(views, include_student: bool, include_reference: bool) -> Tuple[str, ...]:
    if views is None:
        requested = set(DEFAULT_VIEWS)
    elif isinstance(views, str):
        requested = {_canonical_view(v) for v in re.split(r"[, ]+", views.strip()) if v}
    elif isinstance(views, bool):
        requested = set(DEFAULT_VIEWS)
    else:
        requested = {_canonical_view(v) for v in views}
    if not include_student:
        requested.discard(STUDENT)
    if not include_reference:
        requested.discard(REFERENCE)
    if not requested:
        raise ValueError("At least one of the student or reference views must be requested")
    return tuple(v for v in DEFAULT_VIEWS if v in requested)

def _exercise_from_args(exercise, reference: Optional[str], common: Optional[str], suffix: str) -> Exercise:
    if isinstance(exercise, Exercise):
        if reference is None:
            return exercise
        return replace(exercise, reference=reference, suffix=suffix or exercise.suffix)
    if isinstance(exercise, Mapping):
        prefix = common or exercise.get("prefix", exercise.get("common", exercise.get("student")))
        hidden = reference or exercise.get("reference", exercise.get("solution", exercise.get("hidden")))
        tail = exercise.get("suffix", suffix)
        if prefix is None or hidden is None:
            raise ValueError("Exercise mapping needs prefix/common and reference/solution keys")
        return Exercise(prefix, hidden, tail)
    if isinstance(exercise, str):
        if reference is not None:
            return Exercise(common if common is not None else exercise, reference, suffix)
        if common is not None:
            return Exercise(common, exercise, suffix)
        return Exercise.from_source(exercise)
    if isinstance(exercise, Sequence):
        parts = list(exercise)
        if len(parts) == 2:
            return Exercise(*parts)
        if len(parts) == 3:
            return Exercise(*parts)
        raise ValueError("Exercise sequence must contain prefix, reference, and optionally suffix")
    raise TypeError("annotate_exercise expects an Exercise, source string, sequence, or mapping")

def _clone_code(code):
    if code is None:
        return None
    return type(code)(contents=code.contents, props=deepcopy(code.props))

def _clone_hypothesis(h):
    return type(h)(names=type(h.names)(h.names),
                   body=_clone_code(h.body),
                   type=_clone_code(h.type),
                   props=deepcopy(h.props))

def _clone_goal(g):
    return type(g)(name=g.name,
                   conclusion=_clone_code(g.conclusion),
                   hypotheses=[_clone_hypothesis(h) for h in g.hypotheses],
                   props=deepcopy(g.props))

def _clone_message(m):
    return type(m)(contents=m.contents, props=deepcopy(m.props))

def _clone_output(o):
    if isinstance(o, core.Goals):
        return core.Goals([_clone_goal(g) for g in o.goals])
    if isinstance(o, core.Messages):
        return core.Messages([_clone_message(m) for m in o.messages])
    return o

def _clone_sentence(s: Sentence) -> Sentence:
    return Sentence(contents=s.contents,
                    messages=[Message(contents=m.contents) for m in s.messages],
                    goals=[Goal(name=g.name, conclusion=g.conclusion,
                                hypotheses=[Hypothesis(names=list(h.names), body=h.body, type=h.type)
                                            for h in g.hypotheses])
                           for g in s.goals])

def _clone_fragment(fr: Fragment) -> Fragment:
    if isinstance(fr, Sentence):
        return _clone_sentence(fr)
    if isinstance(fr, RichSentence):
        return type(fr)(input=_clone_code(fr.input),
                        outputs=[_clone_output(o) for o in fr.outputs],
                        annots=deepcopy(fr.annots),
                        prefixes=list(fr.prefixes),
                        suffixes=list(fr.suffixes),
                        props=deepcopy(fr.props))
    if isinstance(fr, Text):
        return Text(contents=fr.contents)
    return deepcopy(fr)

def _clone_fragments(fragments: Iterable[Fragment]) -> List[Fragment]:
    return [_clone_fragment(fr) for fr in fragments]

def _make_driver(
        driver: Optional[Union[Driver, type]],
        configs: Optional[core.DriverConfigs],
        lang: str,
        fpath: core._Path,
        driver_name: Optional[str]) -> Driver:
    if isinstance(driver, Driver) or (driver is not None and not isinstance(driver, type)
                                      and hasattr(driver, "annotate")):
        return driver
    if isinstance(driver, type) and issubclass(driver, Driver):
        return driver(fpath=fpath)
    if driver_name is None and configs is None and lang == "coq":
        try:
            if core.resolve_driver("coq", "sertop").autoselect():
                driver_name = "sertop"
        except ValueError:
            pass
    configs = configs or core.DriverConfigs.default()
    if driver_name:
        configs.language_drivers[lang] = driver_name
    return configs.init_driver(lang, fpath)

def annotate_exercise(
        exercise: Optional[Union[Exercise, str, Sequence[str], Mapping[str, str]]] = None,
        reference: Optional[str] = None,
        *,
        common: Optional[str] = None,
        prefix: Optional[str] = None,
        suffix: str = "",
        lang: str = "coq",
        driver: Optional[Union[Driver, type]] = None,
        driver_name: Optional[str] = None,
        configs: Optional[core.DriverConfigs] = None,
        fpath: core._Path = "-",
        views: Optional[Union[str, Iterable[str]]] = None,
        include_student: bool = True,
        include_reference: bool = True,
        isolate: bool = False,
        cache_directory: Optional[core._Path] = None,
        cache_compression: Optional[str] = None,
        **options: Any) -> ExerciseViews:
    """Annotate learner and reference views of one exercise.

    ``exercise`` may be an :class:`Exercise`, a source string containing a
    reference marker, a ``(prefix, reference[, suffix])`` sequence, or a
    mapping with the corresponding keys.  Passing `reference` separately
    supports the concise ``annotate_exercise(prefix, reference)`` spelling.

    Both views are annotated in one prover session when both are requested:
    the learner's prefix is executed once, and the reference view continues
    from that exact state.  When only the learner view is requested, the hidden
    continuation is never sent to the prover.

    By default the common prefix's raw annotation objects are shared between
    the two views, while each view builds its own rich fragments and labels.
    Set `isolate=True` to clone every sentence and goal object as well.
    """
    if "reference_output" in options:
        include_reference = bool(options.pop("reference_output"))
    if "with_reference" in options:
        include_reference = bool(options.pop("with_reference"))
    if "include_solution" in options:
        include_reference = bool(options.pop("include_solution"))
    if "solution_output" in options:
        include_reference = bool(options.pop("solution_output"))
    if "reference_view" in options:
        include_reference = bool(options.pop("reference_view"))
    if "student_view" in options:
        include_student = bool(options.pop("student_view"))
    if options:
        raise TypeError("Unexpected options: {}".format(", ".join(sorted(options))))

    if isinstance(reference, bool):
        include_reference = reference
        reference = None

    if exercise is None:
        exercise = prefix if prefix is not None else common
        if exercise is None:
            raise TypeError("annotate_exercise needs an exercise source or a prefix/common part")
        if prefix is not None and common is not None and prefix != common:
            raise ValueError("Pass either prefix or common, not both")

    exercise = _exercise_from_args(exercise, reference, common, suffix)
    requested = _normalize_views(views, include_student, include_reference)

    chunks = [exercise.prefix]
    if REFERENCE in requested:
        if exercise.reference:
            chunks.append(exercise.reference)
        if exercise.suffix:
            chunks.append(exercise.suffix)

    drv = _make_driver(driver, configs, lang, fpath, driver_name)
    if cache_directory is None:
        annotated = drv.annotate(chunks)
    else:
        from .json import CacheSet
        with CacheSet(cache_directory, fpath, cache_compression) as caches:
            annotated = caches[lang].update(chunks, drv)
    if len(annotated) != len(chunks):
        raise ValueError("Prover returned an unexpected number of annotated chunks")

    parts = annotated
    raw: Dict[str, List[Fragment]] = {STUDENT: parts[0]}
    if REFERENCE in requested:
        raw[REFERENCE] = [fr for chunk in parts for fr in chunk]

    outputs: Dict[str, ExerciseView] = {}
    for name in requested:
        fragments = _clone_fragments(raw[name]) if isolate else raw[name]
        chunk_list = [exercise.prefix]
        if name == REFERENCE:
            if exercise.reference:
                chunk_list.append(exercise.reference)
            if exercise.suffix:
                chunk_list.append(exercise.suffix)
        outputs[name] = ExerciseView(name, exercise, chunk_list, fragments)

    return ExerciseViews(exercise, outputs)

def annotate_views(*args: Any, **kwargs: Any) -> ExerciseViews:
    """Alias for :func:`annotate_exercise`."""
    return annotate_exercise(*args, **kwargs)

def annotate_exercise_views(*args: Any, **kwargs: Any) -> ExerciseViews:
    """Alias for :func:`annotate_exercise`."""
    return annotate_exercise(*args, **kwargs)

def annotate_student(*args: Any, **kwargs: Any) -> ExerciseViews:
    """Annotate only the learner view."""
    kwargs["views"] = (STUDENT,)
    return annotate_exercise(*args, **kwargs)

def annotate_reference(*args: Any, **kwargs: Any) -> ExerciseViews:
    """Annotate only the complete reference view."""
    kwargs["views"] = (REFERENCE,)
    return annotate_exercise(*args, **kwargs)

annotate = annotate_exercise
split_exercise = Exercise.from_source
exercise_from_source = Exercise.from_source

