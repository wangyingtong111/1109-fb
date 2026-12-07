.. change::
    :tags: feature, revision

    Added :meth:`.RevisionMap.build_plan` (also exposed as
    :meth:`.ScriptDirectory.build_plan`) which returns a
    :class:`.MigrationPlan` with stable, reproducible step ordering for
    code review and plan comparison across Alembic environments.  The
    plan honours the real directed revision graph -- both
    ``down_revision`` edges and cross-branch ``depends_on`` edges -- and
    only tie-breaks genuinely independent candidates by their real
    revision identifier, so different directory traversal orders or
    legal parallel branch orders no longer produce different plans.
    Each :class:`.PlanStep` exposes its predecessors and the reasons why
    the revision is included (target, ``down_revision`` or
    ``depends_on``), and a plan targeted at a single head contains only
    that head's closure.  The legacy upgrade traversal used by the
    ordinary migration entry points is unchanged.
