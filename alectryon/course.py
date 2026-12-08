"""Context-aware annotation for Coq courses and exercise collections.

The regular Alectryon pipeline runs every code block of a document in one
continuous prover session.  That is the right default for a single proof spread
over several blocks, but it is not the right default for a course: an exercise
that only *declares* an auxiliary lemma must not make that lemma visible to an
unrelated standalone example.

This module adds an explicit middle ground.  A course is a list of named
contexts and named snippets.  Each context declares:

* the imports that are intrinsic to the exercise (``imports``),
* the contexts whose exported premises it is allowed to see (``depends``),
* optional setup declarations that are not displayed as exercises
  (``declarations``).

Snippets are annotated in a fresh prover session containing only their
context's import plan.  A snippet marked ``premise=True`` is exported to
dependent contexts; ordinary snippets are never exported implicitly.  Since the
plan is computed from declarations rather than from document order, moving a
standalone example before or after the chapter that declares a lemma does not
change either result.

The result is intentionally Python-friendly (``AnnotatedCourse`` and friends)
and JSON-friendly (``Course.to_dict`` / ``AnnotatedCourse.to_dict``).  For
passing snippets, the default verifier runs an independent ``coqc`` process and
records the actual lemma types and the premises referenced by the snippet.
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import core

__all__ = [
    "Premise", "CourseContext", "CourseSnippet", "Course", "AnnotatedSnippet",
    "AnnotatedCourse", "VerificationResult", "annotate_course", "annotate",
    "annotate_json", "load_course", "loads_course", "plan_imports",
]


_DECL_RE = re.compile(
    r"""
    ^\s*
    (?:(?:Local|Global|Polymorphic|Monomorphic|Cumulative|NonCumulative|Private)\s+)*
    (Lemma|Theorem|Definition|Fixpoint|CoFixpoint|Inductive|Variant|Record|
     Structure|Class|Instance|Corollary|Example|Fact|Remark|Axiom|Parameter|
     Hypothesis|Variable|Let)\s+
    ([A-Za-z0-9_'.]+)
    """,
    re.MULTILINE | re.VERBOSE,
)

_IMPORT_NAME_RE = re.compile(
    r"\b(?:From\s+([A-Za-z0-9_'.]+)\s+)?Require\s+(?:Import\s+|Export\s+)?([A-Za-z0-9_'.]+)"
)

_COQC_LOC_RE = re.compile(
    r'File\s+"[^"]*",\s+line\s+(\d+),\s+characters\s+(\d+)-(\d+)'
)


class _Missing:
    pass


def _first(obj: Mapping[str, Any], keys: Sequence[str], default: Any = _Missing):
    for key in keys:
        if key in obj:
            return obj[key]
    if default is _Missing:
        raise KeyError(keys[0])
    return default


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "no", "off", "none"}
    return bool(value)


def _as_tuple(value: Any) -> Tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value)
    return (str(value),)


def _as_code(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(str(v) for v in value)
    return str(value)


def _normalize_expected(value: Any) -> Optional[bool]:
    """Translate common spellings of expected success/failure to a bool."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"fail", "fails", "failure", "error", "false", "no"}:
            return False
        if lowered in {"pass", "passes", "success", "true", "yes", "ok"}:
            return True
    return bool(value)


def _join_commands(parts: Iterable[str]) -> str:
    parts = [p for p in (str(part).strip() for part in parts) if p]
    return "\n".join(parts)


def _ensure_newline(source: str) -> str:
    return source if source.endswith("\n") or not source else source + "\n"


def _declared_names(code: str) -> List[str]:
    """Return named declarations introduced by `code`, in source order."""
    return [match.group(2) for match in _DECL_RE.finditer(code)]


def _import_names(code: str) -> List[str]:
    names: List[str] = []
    for match in _IMPORT_NAME_RE.finditer(code):
        name = match.group(2)
        if name not in names:
            names.append(name)
    return names


def _mentions(code: str, names: Iterable[str]) -> List[str]:
    mentioned: List[str] = []
    for name in names:
        if re.search(r"(?<![A-Za-z0-9_'.])" + re.escape(name) + r"(?![A-Za-z0-9_'.])", code):
            mentioned.append(name)
    return mentioned


@dataclass(frozen=True)
class Premise:
    """One command that is visible before a snippet runs.

    ``origin`` is ``"chapter"`` for commands inherited from a previous context
    and ``"exercise"`` for commands declared by the snippet's own context.
    ``kind`` is ``"import"`` or ``"declaration"``.
    """
    kind: str
    origin: str
    context: str
    code: str
    name: Optional[str] = None
    type: Optional[str] = None
    snippet: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "origin": self.origin,
            "context": self.context,
            "code": self.code,
            "name": self.name,
            "type": self.type,
            "snippet": self.snippet,
        }


@dataclass(frozen=True)
class CourseContext:
    name: str
    imports: Tuple[str, ...] = ()
    declarations: Tuple[str, ...] = ()
    depends: Tuple[str, ...] = ()
    lang: str = "coq"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "lang": self.lang,
            "imports": list(self.imports),
            "declarations": list(self.declarations),
            "depends": list(self.depends),
        }


@dataclass(frozen=True)
class CourseSnippet:
    name: str
    context: str
    code: str
    premise: bool = False
    verify: bool = True
    expected: Optional[bool] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "context": self.context,
            "code": self.code,
            "premise": self.premise,
            "verify": self.verify,
            "expected": self.expected,
        }


@dataclass
class Course:
    contexts: Dict[str, CourseContext]
    snippets: Tuple[CourseSnippet, ...]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Keep the public constructor convenient while validating names early.
        if not isinstance(self.contexts, dict):
            self.contexts = {c.name: c for c in self.contexts} # type: ignore[arg-type]
        self.contexts = dict(self.contexts)
        self.snippets = tuple(self.snippets)
        names: Dict[str, CourseSnippet] = {}
        for snippet in self.snippets:
            if snippet.name in names:
                raise ValueError(f"Duplicate snippet name: {snippet.name!r}")
            names[snippet.name] = snippet
            if snippet.context not in self.contexts:
                raise ValueError(
                    f"Snippet {snippet.name!r} references unknown context "
                    f"{snippet.context!r}"
                )
        for name, ctx in self.contexts.items():
            if name != ctx.name:
                raise ValueError(f"Context key {name!r} does not match its name {ctx.name!r}")
            for dep in ctx.depends:
                if dep not in self.contexts:
                    raise ValueError(
                        f"Context {name!r} depends on unknown context {dep!r}"
                    )
        self._snippets_by_context: Dict[str, List[CourseSnippet]] = {
            name: [] for name in self.contexts
        }
        for snippet in self.snippets:
            self._snippets_by_context[snippet.context].append(snippet)

    # Construction
    # ------------

    @classmethod
    def from_dict(cls, obj: Mapping[str, Any], default_lang: str = "coq") -> "Course":
        if not isinstance(obj, Mapping):
            raise ValueError("A course must be a JSON object")
        if "course" in obj and isinstance(obj["course"], Mapping):
            obj = obj["course"]

        contexts_raw = _first(obj, ("contexts", "chapters", "sections"), default=None)
        snippets_raw = _first(
            obj,
            ("snippets", "paragraphs", "fragments", "goals", "examples", "checks"),
            default=None,
        )

        context_specs: List[Dict[str, Any]] = []
        if isinstance(contexts_raw, Mapping):
            for name, spec in contexts_raw.items():
                if isinstance(spec, Mapping):
                    context_specs.append({"name": name, **dict(spec)})
                else:
                    context_specs.append({"name": name, "declarations": spec})
        elif isinstance(contexts_raw, (list, tuple)):
            for spec in contexts_raw:
                if isinstance(spec, Mapping):
                    context_specs.append(dict(spec))
                else:
                    context_specs.append({"name": str(spec)})

        snippet_specs: List[Dict[str, Any]] = []
        if isinstance(snippets_raw, Mapping):
            for name, spec in snippets_raw.items():
                if isinstance(spec, Mapping):
                    snippet_specs.append({"name": name, **dict(spec)})
                else:
                    snippet_specs.append({"name": name, "code": spec})
        elif isinstance(snippets_raw, (list, tuple)):
            for spec in snippets_raw:
                if isinstance(spec, Mapping):
                    snippet_specs.append(dict(spec))
                elif isinstance(spec, str):
                    snippet_specs.append({"code": spec})
                else:
                    raise ValueError(f"Invalid snippet specification: {spec!r}")

        # Contexts may contain inline snippets; they are collected here.
        contexts: Dict[str, CourseContext] = {}
        for index, spec in enumerate(context_specs):
            name = str(_first(spec, ("name", "id", "title", "context"), default=f"context-{index}"))
            imports = _as_tuple(_first(spec, ("imports", "local_imports", "require", "requires"), default=()))
            declarations = _as_tuple(_first(
                spec,
                ("declarations", "premises", "setup", "code"),
                default=(),
            ))
            depends = _as_tuple(_first(
                spec,
                ("depends", "uses", "prior", "after", "contexts"),
                default=(),
            ))
            lang = str(_first(spec, ("lang", "language"), default=default_lang))
            if name in contexts:
                raise ValueError(f"Duplicate context name: {name!r}")
            contexts[name] = CourseContext(name, imports, declarations, depends, lang)
            for inline in _first(spec, ("snippets", "paragraphs", "exercises", "goals"), default=()):
                if isinstance(inline, Mapping):
                    snippet_specs.append({"context": name, **dict(inline)})
                else:
                    snippet_specs.append({"context": name, "code": inline})

        snippets: List[CourseSnippet] = []
        seen_names: Dict[str, bool] = {}
        for index, spec in enumerate(snippet_specs):
            name = str(_first(spec, ("name", "id", "title"), default=f"snippet-{index}"))
            if name in seen_names:
                raise ValueError(f"Duplicate snippet name: {name!r}")
            seen_names[name] = True
            context = str(_first(
                spec,
                ("context", "exercise", "chapter", "section"),
                default="default",
            ))
            code = _as_code(_first(spec, ("code", "contents", "source", "text", "commands"), default=""))
            premise = _as_bool(_first(spec, ("premise", "export", "shared", "is_premise"), default=False))
            verify = _as_bool(_first(spec, ("verify", "check", "compile"), default=True), True)
            expected = _normalize_expected(_first(
                spec,
                ("expected", "expect", "success", "passes"),
                default=None,
            ))
            if expected is None and _as_bool(_first(spec, ("expect_failure", "failure", "fails"), default=False)):
                expected = False
            snippets.append(CourseSnippet(name, context, code, premise, verify, expected))
            if context not in contexts:
                contexts[context] = CourseContext(context, lang=default_lang)

        return cls(contexts, tuple(snippets), metadata={
            k: v for k, v in obj.items()
            if k not in {"contexts", "chapters", "sections", "snippets", "paragraphs",
                         "fragments", "goals", "examples", "checks", "course"}
        })

    @classmethod
    def loads(cls, source: str, default_lang: str = "coq") -> "Course":
        from .json import loads
        return cls.from_dict(loads(source), default_lang)

    @classmethod
    def load(cls, path: core._Path, default_lang: str = "coq") -> "Course":
        text = Path(path).read_text(encoding="utf-8")
        return cls.loads(text, default_lang)

    def to_dict(self) -> Dict[str, Any]:
        return {
            **self.metadata,
            "contexts": [ctx.to_dict() for ctx in self.contexts.values()],
            "snippets": [snippet.to_dict() for snippet in self.snippets],
        }

    # Dependency planning
    # -------------------

    def _context_closure(self, name: str) -> List[str]:
        """Return `name` and its dependencies in stable topological order."""
        seen: Dict[str, str] = {}
        ordered: List[str] = []

        def visit(ctx_name: str) -> None:
            state = seen.get(ctx_name)
            if state == "done":
                return
            if state == "active":
                raise ValueError(f"Dependency cycle involving context {ctx_name!r}")
            ctx = self.contexts.get(ctx_name)
            if ctx is None:
                raise ValueError(f"Unknown context: {ctx_name!r}")
            seen[ctx_name] = "active"
            for dep in ctx.depends:
                visit(dep)
            seen[ctx_name] = "done"
            ordered.append(ctx_name)

        visit(name)
        return ordered

    def _premises_for(self, context: str, exclude_snippet: Optional[str] = None) -> List[Premise]:
        closure = self._context_closure(context)
        premises: List[Premise] = []
        seen: set[Tuple[str, str, str]] = set()

        def add(premise: Premise) -> None:
            key = (premise.context, premise.kind, premise.code)
            if key not in seen:
                seen.add(key)
                premises.append(premise)

        for ctx_name in closure:
            ctx = self.contexts[ctx_name]
            origin = "exercise" if ctx_name == context else "chapter"
            for command in ctx.imports:
                names = _import_names(command)
                add(Premise("import", origin, ctx_name, command,
                            name=names[0] if names else None))
            for command in ctx.declarations:
                names = _declared_names(command)
                add(Premise("declaration", origin, ctx_name, command,
                            name=names[0] if names else None))
            for snippet in self._snippets_by_context[ctx_name]:
                if snippet.premise and snippet.name != exclude_snippet:
                    names = _declared_names(snippet.code)
                    add(Premise("declaration", origin, ctx_name, snippet.code,
                                name=names[0] if names else None, snippet=snippet.name))
        return premises

    def premises_for(self, context: str, exclude_snippet: Optional[str] = None) -> List[Premise]:
        """Return the complete visibility plan for `context`."""
        return self._premises_for(context, exclude_snippet)

    def prelude_for(self, context: str, exclude_snippet: Optional[str] = None) -> str:
        return _join_commands(p.code for p in self._premises_for(context, exclude_snippet))

    def import_plan(self) -> Dict[str, Dict[str, Any]]:
        """Return a per-snippet import/visibility plan without running Coq."""
        plan: Dict[str, Dict[str, Any]] = {}
        for snippet in self.snippets:
            premises = self._premises_for(snippet.context, exclude_snippet=snippet.name)
            plan[snippet.name] = {
                "context": snippet.context,
                "premise": snippet.premise,
                "expected": snippet.expected,
                "imports": [p.to_dict() for p in premises if p.origin == "exercise" and p.kind == "import"],
                "prior": [p.to_dict() for p in premises if p.origin == "chapter"],
                "local_declarations": [
                    p.to_dict() for p in premises
                    if p.origin == "exercise" and p.kind == "declaration"
                ],
                "prelude": _join_commands(p.code for p in premises),
            }
        return plan

    def context_source(self, context: str, include_snippets: bool = False) -> str:
        """Return a standalone Coq source file for one context."""
        prelude = self.prelude_for(context)
        parts = [prelude] if prelude else []
        if include_snippets:
            parts.extend(snippet.code for snippet in self._snippets_by_context[context])
        return _ensure_newline(_join_commands(parts))

    # Annotation
    # ----------

    def annotate(
        self,
        *,
        fpath: core._Path = "-",
        cache_directory: Optional[core._Path] = None,
        cache_compression: Optional[str] = None,
        driver_configs: Optional[core.DriverConfigs] = None,
        verify: bool = True,
        coqc_bin: Optional[str] = None,
        coqc_args: Sequence[str] = (),
        timeout: float = 30,
        collect_types: bool = True,
        observer: Optional[core.Observer] = None,
    ) -> "AnnotatedCourse":
        """Annotate every snippet in its own declared context.

        Each snippet runs in a fresh prover session whose prelude is computed
        from context declarations, never from the document's presentation order.
        Cache entries are keyed by snippet/context and by the full prelude text,
        so changing one short isolated paragraph does not invalidate unrelated
        chapter checks.
        """
        from .json import CacheSet
        driver_configs = driver_configs or core.DriverConfigs.default()
        recorder = observer or _RecordingObserver()
        annotated: List[AnnotatedSnippet] = []
        coqc = _resolve_coqc(coqc_bin)

        with CacheSet(cache_directory, fpath, cache_compression) as caches:
            for snippet in self.snippets:
                ctx = self.contexts[snippet.context]
                premises = self._premises_for(ctx.name, exclude_snippet=snippet.name)
                prelude = _join_commands(p.code for p in premises)
                display_source = _join_commands((prelude, snippet.code))
                cache_key = _course_cache_key(ctx.lang, ctx.name, snippet.name)
                chunks = [prelude, snippet.code] if prelude else [snippet.code]
                fragments: List[core.Fragment] = []
                annotation_error: Optional[Dict[str, Any]] = None
                driver_error: Optional[str] = None

                try:
                    driver = driver_configs.init_driver(ctx.lang, fpath)
                    driver.observer = recorder
                    with nullcontext(recorder):
                        annotated_chunks = caches[cache_key].update(chunks, driver)
                    fragments = annotated_chunks[-1] if annotated_chunks else []
                except Exception as exc: # pylint: disable=broad-except
                    driver_error = str(exc)
                    annotation_error = {
                        "stage": "annotation",
                        "message": driver_error,
                        "snippet": snippet.name,
                        "context": snippet.context,
                        "source": snippet.code,
                    }

                verification = (
                    _verify_snippet(
                        prelude, snippet.code, premises, coqc, tuple(coqc_args),
                        timeout, collect_types,
                    )
                    if verify and snippet.verify
                    else VerificationResult.unchecked(coqc, snippet.code)
                )

                ok: Optional[bool] = verification.ok
                if ok is None and driver_error is not None:
                    ok = False
                expected_met = None if snippet.expected is None or ok is None else ok == snippet.expected

                if snippet.expected is None:
                    status = "pass" if ok is True else "fail" if ok is False else "unchecked"
                elif ok is None:
                    status = "unchecked"
                elif ok == snippet.expected:
                    status = "expected-failure" if ok is False else "pass"
                else:
                    status = "unexpected-success" if ok else "unexpected-failure"

                error = annotation_error or verification.error
                if error is not None and ok is False:
                    error = {
                        **error,
                        "snippet": snippet.name,
                        "context": snippet.context,
                        "source": snippet.code,
                    }

                available = _available_lemmas(display_source, verification.types)
                references = _mentions(snippet.code, [lemma["name"] for lemma in available])
                typed_premises = [
                    replace(p, type=verification.types[p.name]) if p.name in verification.types else p
                    for p in premises
                ]

                annotated.append(AnnotatedSnippet(
                    snippet=snippet,
                    fragments=fragments,
                    premises=typed_premises,
                    available_lemmas=available,
                    references=references,
                    status=status,
                    ok=ok,
                    expected_met=expected_met,
                    error=error,
                    verification=verification,
                    annotation_error=annotation_error,
                ))

        return AnnotatedCourse(self, annotated)

    # Convenience verification helpers
    # --------------------------------

    def verify_context(
        self,
        context: str,
        *,
        include_snippets: bool = False,
        coqc_bin: Optional[str] = None,
        coqc_args: Sequence[str] = (),
        timeout: float = 30,
    ) -> VerificationResult:
        """Compile one context independently with `coqc`."""
        source = self.context_source(context, include_snippets=include_snippets)
        return _run_coqc(_resolve_coqc(coqc_bin), tuple(coqc_args), source,
                         timeout=timeout, prelude_lines=0, snippet="<context>")


@dataclass
class VerificationResult:
    ok: Optional[bool]
    stdout: str = ""
    stderr: str = ""
    types: Dict[str, str] = field(default_factory=dict)
    error: Optional[Dict[str, Any]] = None
    coqc: Optional[str] = None
    source: str = ""
    cached: bool = False

    @classmethod
    def unchecked(cls, coqc: Optional[str], source: str) -> "VerificationResult":
        return cls(None, coqc=coqc, source=source)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "types": dict(self.types),
            "error": self.error,
            "coqc": self.coqc,
            "cached": self.cached,
        }


@dataclass
class AnnotatedSnippet:
    snippet: CourseSnippet
    fragments: List[core.Fragment]
    premises: List[Premise]
    available_lemmas: List[Dict[str, Any]]
    references: List[str]
    status: str
    ok: Optional[bool]
    expected_met: Optional[bool]
    error: Optional[Dict[str, Any]]
    verification: VerificationResult
    annotation_error: Optional[Dict[str, Any]] = None

    @property
    def accepted(self) -> bool:
        return self.status in {"pass", "expected-failure"} and self.expected_met is not False

    def _premise_groups(self) -> Dict[str, List[Dict[str, Any]]]:
        prior = [p.to_dict() for p in self.premises if p.origin == "chapter"]
        local = [p.to_dict() for p in self.premises if p.origin == "exercise"]
        return {
            "all": [p.to_dict() for p in self.premises],
            "prior": prior,
            "prior_imports": [p for p in prior if p["kind"] == "import"],
            "prior_declarations": [p for p in prior if p["kind"] == "declaration"],
            "imports": [p for p in local if p["kind"] == "import"],
            "local_declarations": [p for p in local if p["kind"] == "declaration"],
            "local": local,
        }

    def to_dict(self, encode_fragments: bool = False) -> Dict[str, Any]:
        fragments: Any = self.fragments
        if encode_fragments:
            from .json import PlainSerializer
            fragments = PlainSerializer.encode(self.fragments)
        return {
            **self.snippet.to_dict(),
            "status": self.status,
            "ok": self.ok,
            "expected_met": self.expected_met,
            "accepted": self.accepted,
            "premises": self._premise_groups(),
            "available_lemmas": self.available_lemmas,
            "references": self.references,
            "error": self.error,
            "verification": self.verification.to_dict(),
            "annotated": fragments,
        }


@dataclass
class AnnotatedCourse:
    course: Course
    snippets: List[AnnotatedSnippet]

    @property
    def accepted(self) -> bool:
        return all(snippet.accepted for snippet in self.snippets)

    def by_name(self, name: str) -> AnnotatedSnippet:
        for snippet in self.snippets:
            if snippet.snippet.name == name:
                return snippet
        raise KeyError(name)

    def to_dict(self, encode_fragments: bool = False) -> Dict[str, Any]:
        return {
            "version": 1,
            "kind": "alectryon-course",
            "contexts": [self.course.contexts[name].to_dict()
                         for name in self.course.contexts],
            "import_plan": self.course.import_plan(),
            "snippets": [snippet.to_dict(encode_fragments=encode_fragments)
                         for snippet in self.snippets],
            "accepted": self.accepted,
        }


class _RecordingObserver(core.Observer):
    """Collect prover diagnostics without writing them to stderr."""

    def __init__(self) -> None:
        super().__init__()
        self.notifications: List[core.Notification] = []

    def _notify(self, notification: core.Notification) -> None:
        self.notifications.append(notification)

    def __enter__(self) -> "_RecordingObserver":
        return self

    def __exit__(self, *_exc: Any) -> bool:
        return False


_VERIFY_MEMO: Dict[Tuple[str, str], VerificationResult] = {}


def _resolve_coqc(coqc_bin: Optional[str]) -> Optional[str]:
    if coqc_bin:
        return coqc_bin
    return shutil.which("coqc") or shutil.which("rocq")


def _course_cache_key(lang: str, context: str, snippet: str) -> str:
    return f"{lang}:course:{context}:{snippet}"


def _check_commands(premises: Sequence[Premise], collect_types: bool) -> List[str]:
    if not collect_types:
        return []
    names: List[str] = []
    for premise in premises:
        if premise.name and premise.name not in names:
            names.append(premise.name)
    return [f"Check {name}." for name in names]


def _verify_snippet(
    prelude: str,
    code: str,
    premises: Sequence[Premise],
    coqc: Optional[str],
    coqc_args: Tuple[str, ...],
    timeout: float,
    collect_types: bool,
) -> VerificationResult:
    if coqc is None:
        return VerificationResult.unchecked(None, code)
    checks = _check_commands(premises, collect_types)
    source = _join_commands((prelude, code, *checks))
    source = _ensure_newline(source)
    prelude_lines = _ensure_newline(prelude).count("\n") if prelude else 0
    return _run_coqc(coqc, coqc_args, source, timeout, prelude_lines, "<snippet>")


def _run_coqc(
    coqc: Optional[str],
    coqc_args: Tuple[str, ...],
    source: str,
    timeout: float,
    prelude_lines: int,
    snippet: str,
) -> VerificationResult:
    if coqc is None:
        return VerificationResult.unchecked(None, source)
    memo_key = (coqc, sha256(source.encode("utf-8")).hexdigest())
    if memo_key in _VERIFY_MEMO:
        previous = _VERIFY_MEMO[memo_key]
        return replace(previous, cached=True)
    # ``tempfile.TemporaryDirectory`` creates directories with an ACL that the
    # Windows sandbox does not grant write access to.  A plain ``os.mkdir`` under
    # the writable temp root avoids that restriction.
    tempdir = Path(tempfile.gettempdir()) / f"alectryon-course-{uuid.uuid4().hex}"
    try:
        tempdir.mkdir()
    except FileExistsError:
        tempdir = Path(tempfile.gettempdir()) / f"alectryon-course-{uuid.uuid4().hex}"
        tempdir.mkdir()
    try:
        path = tempdir / "Exercise.v"
        path.write_text(source, encoding="utf-8")
        completed = subprocess.run(
            [coqc, *coqc_args, str(path)],
            cwd=tempdir,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        shutil.rmtree(tempdir, ignore_errors=True)
        return VerificationResult.unchecked(coqc, source)
    except subprocess.TimeoutExpired as exc:
        shutil.rmtree(tempdir, ignore_errors=True)
        result = VerificationResult(
            False,
            stdout=exc.stdout or "",
            stderr=exc.stderr or "",
            coqc=coqc,
            source=source,
            error={
                "stage": "coqc",
                "message": f"Independent Coq check timed out after {timeout}s.",
                "snippet": snippet,
            },
        )
        _VERIFY_MEMO[memo_key] = result
        return result
    finally:
        shutil.rmtree(tempdir, ignore_errors=True)

    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    types = _parse_check_output(stdout)
    error: Optional[Dict[str, Any]] = None
    if completed.returncode != 0:
        error = _coqc_error(stderr, source, prelude_lines, snippet)
    result = VerificationResult(
        completed.returncode == 0,
        stdout=stdout,
        stderr=stderr,
        types=types,
        error=error,
        coqc=coqc,
        source=source,
    )
    _VERIFY_MEMO[memo_key] = result
    return result


def _coqc_error(stderr: str, source: str, prelude_lines: int, snippet: str) -> Dict[str, Any]:
    line = None
    characters = None
    if match := _COQC_LOC_RE.search(stderr):
        line = int(match.group(1))
        characters = (int(match.group(2)), int(match.group(3)))
    lines = source.splitlines()
    affected = None
    if line is not None:
        start = max(0, line - 4)
        end = min(len(lines), line + 3)
        affected = "\n".join(lines[start:end])
    message = stderr.strip() or "Independent Coq check failed."
    return {
        "stage": "coqc",
        "message": message,
        "snippet": snippet,
        "line": line,
        "snippet_line": max(1, line - prelude_lines) if line is not None else None,
        "characters": characters,
        "affected_source": affected,
    }


def _parse_check_output(stdout: str) -> Dict[str, str]:
    """Parse ``coqc``'s output for ``Check`` commands."""
    types: Dict[str, str] = {}
    lines = stdout.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].rstrip()
        if not line.strip():
            index += 1
            continue
        # A Check result starts with the name at column 0 and a `: type` line.
        if line and not line[0].isspace() and ":" not in line:
            name = line.strip()
            index += 1
            while index < len(lines) and not lines[index].strip():
                index += 1
            if index < len(lines) and lines[index].lstrip().startswith(":"):
                value = lines[index].strip()[1:].strip()
                index += 1
                while index < len(lines) and lines[index].strip() and lines[index][0].isspace():
                    value += " " + lines[index].strip()
                    index += 1
                if name and value:
                    types[name] = value
                continue
        index += 1
    return types


def _available_lemmas(source: str, types: Mapping[str, str]) -> List[Dict[str, Any]]:
    lemmas: List[Dict[str, Any]] = []
    for name in _declared_names(source):
        if name not in types and any(lemma["name"] == name for lemma in lemmas):
            continue
        lemmas.append({
            "name": name,
            "type": types.get(name),
            "origin": "prelude-or-snippet",
        })
    return lemmas


def annotate_course(
    course: "Course | Mapping[str, Any]",
    *,
    fpath: core._Path = "-",
    cache_directory: Optional[core._Path] = None,
    cache_compression: Optional[str] = None,
    driver_configs: Optional[core.DriverConfigs] = None,
    verify: bool = True,
    coqc_bin: Optional[str] = None,
    coqc_args: Sequence[str] = (),
    timeout: float = 30,
    collect_types: bool = True,
    default_lang: str = "coq",
    observer: Optional[core.Observer] = None,
) -> AnnotatedCourse:
    """Annotate `course`, accepting either a ``Course`` or a JSON object."""
    if not isinstance(course, Course):
        course = Course.from_dict(course, default_lang=default_lang)
    return course.annotate(
        fpath=fpath,
        cache_directory=cache_directory,
        cache_compression=cache_compression,
        driver_configs=driver_configs,
        verify=verify,
        coqc_bin=coqc_bin,
        coqc_args=coqc_args,
        timeout=timeout,
        collect_types=collect_types,
        observer=observer,
    )


def annotate(course: "Course | Mapping[str, Any]", **kwargs: Any) -> AnnotatedCourse:
    return annotate_course(course, **kwargs)


def annotate_json(
    course: "Course | Mapping[str, Any]",
    *,
    encode_fragments: bool = True,
    **kwargs: Any,
) -> Dict[str, Any]:
    return annotate_course(course, **kwargs).to_dict(encode_fragments=encode_fragments)


def load_course(path: core._Path, default_lang: str = "coq") -> Course:
    return Course.load(path, default_lang=default_lang)


def loads_course(source: str, default_lang: str = "coq") -> Course:
    return Course.loads(source, default_lang=default_lang)


def plan_imports(course: "Course | Mapping[str, Any]",
                 default_lang: str = "coq") -> Dict[str, Dict[str, Any]]:
    if not isinstance(course, Course):
        course = Course.from_dict(course, default_lang=default_lang)
    return course.import_plan()
