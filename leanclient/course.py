"""Ordinary ``python -m leanclient.course`` entry point."""

from .grouping_course import (
    BatchReport,
    CourseConclusion,
    DeclarationRegistry,
    GroupingCourse,
    GroupingResult,
    analyze_grouping,
    batch_evaluate,
    evaluate_grouping,
    main,
    run_course,
)

__all__ = [
    "BatchReport",
    "CourseConclusion",
    "DeclarationRegistry",
    "GroupingCourse",
    "GroupingResult",
    "analyze_grouping",
    "batch_evaluate",
    "evaluate_grouping",
    "main",
    "run_course",
]


if __name__ == "__main__":
    raise SystemExit(main())
