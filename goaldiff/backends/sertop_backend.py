"""Goal extraction through the real ``sertop`` REPL (coq-serapi).

Two backend *profiles* share the same ``sertop`` binary but differ in their
pretty-printing configuration.  This mirrors the situation described in the
brief: both entry points talk to the real Coq kernel and extract the same
logical subgoals, yet they lay implicit arguments and multi-hypothesis blocks
out differently.

  * ``sertop-wide``  - large pp_margin, terms stay on one line
  * ``sertop-narrow`` - small pp_margin, terms wrap and indent

The narrow profile is a genuine second entry configuration: it constructs its
own driver with different REPL/PP arguments, so the raw strings change while
the obligations stay identical.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from alectryon.core import Sentence
from alectryon.serapi import SerAPI

from ..core.obligations import BackendResult, Obligation, Step


class _NarrowSerAPI(SerAPI):
    """sertop with a narrow pretty-printing margin."""


@dataclass(frozen=True)
class SertopProfile:
    name: str
    pp_margin: int
    pp_depth: int = 30


WIDE = SertopProfile(name="sertop-wide", pp_margin=80)
NARROW = SertopProfile(name="sertop-narrow", pp_margin=30)


def _make_driver(profile: SertopProfile, fpath: str,
                 sertop_args: Sequence[str]) -> SerAPI:
    if profile is WIDE:
        return SerAPI(args=tuple(sertop_args), fpath=fpath,
                      pp_args={"pp_depth": profile.pp_depth,
                               "pp_margin": profile.pp_margin})
    return _NarrowSerAPI(args=tuple(sertop_args), fpath=fpath,
                         pp_args={"pp_depth": profile.pp_depth,
                                  "pp_margin": profile.pp_margin})


def extract(chunks: Sequence[str], profile: SertopProfile = WIDE,
            fpath: str = "input.v",
            sertop_args: Sequence[str] = ()) -> BackendResult:
    """Run `chunks` through sertop and collect one Step per code sentence.

    Text fragments (whitespace/comments) are skipped.  Each sentence that
    carries goals becomes a :class:`Step`; sentences that close all goals
    simply contribute an empty-obligation step so positions stay aligned
    across backends.
    """
    result = BackendResult(backend=profile.name)
    driver = _make_driver(profile, fpath, sertop_args)
    sentence_index = 0
    try:
        with driver:
            for chunk in chunks:
                for fragment in driver.run(chunk):
                    if not isinstance(fragment, Sentence):
                        continue
                    obligations = tuple(
                        Obligation.from_goal(i, g)
                        for i, g in enumerate(fragment.goals))
                    result.steps.append(
                        Step(sentence_index, fragment.contents, obligations))
                    sentence_index += 1
    except Exception as exc:  # pragma: no cover - surfaced as partial result
        result.ok = False
        result.error = f"{type(exc).__name__}: {exc}"
    return result
