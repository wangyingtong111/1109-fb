import re
from typing import Dict, List, Optional, Union

from coqpyt.coq.lsp.structs import Goal
from coqpyt.coq.structs import (
    InductionRule,
    InductionRuleSet,
    RuleStatus,
    parse_induction_rules,
    parse_induction_rule_check,
)


class RuleQueryMixin(object):
    """Live queries for Coq-generated induction/elimination rules.

    Subclasses provide an auxiliary coq-lsp document through
    :attr:`_rule_aux_file`; this document must reflect the currently executed
    prefix of the user's file.  Rules are deliberately not inserted into the
    source-level context, and every query is scoped to the selected family.
    """

    @property
    def _rule_aux_file(self):
        raise NotImplementedError

    def __query_family_members(self, name: str) -> List[str]:
        message, diagnostics = self._rule_aux_file.query(
            f"Print {name}.", "Print", name
        )
        if message is None or any(
            diagnostic.severity == 1 for diagnostic in diagnostics
        ):
            return [name]

        prefix = name.rsplit(".", 1)[0] + "." if "." in name else ""
        members = []
        for match in re.finditer(
            r"(?:Inductive|CoInductive|with)\s+([^\s:]+)\s*:",
            message,
        ):
            member = match.group(1)
            if prefix and "." not in member:
                member = prefix + member
            if member not in members:
                members.append(member)
        return members if len(members) > 0 else [name]

    @staticmethod
    def __same_family_member(member: str, family: List[str]) -> bool:
        short_member = member.split(".")[-1]
        return any(short_member == candidate.split(".")[-1] for candidate in family)

    def get_induction_rules(
        self,
        name: str,
        *,
        sorts: Optional[List[str]] = None,
        include_missing: bool = False,
        rule_names: Optional[List[str]] = None,
    ) -> InductionRuleSet:
        """Get live elimination rules for an inductive family.

        Only the requested family is queried; the complete context is not
        scanned and generated rules are not inserted into ``context.terms``.
        Rules that Coq did not generate (for example after
        ``Unset Elimination Schemes``) are only reported when explicitly
        requested with ``include_missing=True`` or via ``rule_names``.

        Args:
            name (str): Inductive type (or any member of a mutual family).
            sorts (Optional[List[str]]): Sorts to query. Defaults to
                ``["Prop", "Type", "Set", "SProp"]``.
            include_missing (bool): Also report standard scheme names that are
                absent from the current context.
            rule_names (Optional[List[str]]): Explicit rule names to check in
                addition to the rules discovered for the family.

        Returns:
            InductionRuleSet: Rules with typed coverage and IH information.
        """

        sorts = ["Prop", "Type", "Set", "SProp"] if sorts is None else sorts
        family = self.__query_family_members(name)
        rules: Dict[str, InductionRule] = {}

        for member in family:
            for sort in sorts:
                pattern = f"(forall P : {member} -> {sort}, _)"
                message, diagnostics = self._rule_aux_file.query(
                    f"Search {pattern}.", "Search", pattern
                )
                if message is None or any(
                    diagnostic.severity == 1 for diagnostic in diagnostics
                ):
                    continue
                for rule in parse_induction_rules(message):
                    if len(rule.members) == 0:
                        continue
                    if not self.__same_family_member(rule.members[0], family):
                        continue
                    if rule.name not in rules:
                        rules[rule.name] = rule

        if rule_names is not None:
            for rule_name in rule_names:
                if rule_name not in rules:
                    rules[rule_name] = self.get_induction_rule(
                        rule_name, inductive=name
                    )

        if include_missing:
            suffix = {"Prop": "ind", "Type": "rect", "Set": "rec", "SProp": "sind"}
            for member in family:
                for sort in sorts:
                    if sort not in suffix:
                        continue
                    rule_name = f"{member}_{suffix[sort]}"
                    if rule_name not in rules:
                        rules[rule_name] = self.get_induction_rule(
                            rule_name, inductive=member
                        )

        return InductionRuleSet(rules.values())

    # Natural aliases for callers that use Coq's "elimination rule" wording.
    get_elimination_rules = get_induction_rules
    get_induction_schemes = get_induction_rules
    get_elimination_schemes = get_induction_rules
    get_inductive_rules = get_induction_rules
    get_eliminator_rules = get_induction_rules

    def get_induction_rule(
        self,
        rule_name: str,
        *,
        inductive: Optional[str] = None,
    ) -> InductionRule:
        """Check one rule by name in the current Coq context."""

        message, diagnostics = self._rule_aux_file.query(
            f"Check {rule_name}.", "Check", rule_name
        )
        failed = any(diagnostic.severity == 1 for diagnostic in diagnostics)
        if isinstance(message, str):
            lowered = message.lower()
            failed = failed or "not found in the current environment" in lowered

        rule = parse_induction_rule_check(rule_name, message, error=failed)
        if rule.missing and inductive is not None:
            rule.member = inductive
        return rule

    get_elimination_rule = get_induction_rule
    get_induction_scheme = get_induction_rule
    get_rule = get_induction_rule

    def check_induction_rule(
        self,
        rule_name: str,
        *,
        inductive: Optional[str] = None,
        goal: Optional[Union[str, Goal]] = None,
    ) -> InductionRule:
        """Check existence and, when possible, applicability to a real goal.

        If ``goal`` is omitted and the file is currently inside a proof, the
        current first goal is used.  The check runs ``apply`` in the auxiliary
        Coq session and restores it afterwards, so it does not alter the user's
        file or proof state.
        """

        rule = self.get_induction_rule(rule_name, inductive=inductive)
        if not rule.available:
            return rule

        if goal is None and not getattr(self, "in_proof", False):
            return rule

        if isinstance(goal, Goal):
            goal_text = goal.ty
        elif goal is not None:
            goal_text = str(goal)
        else:
            goal_text = None

        if goal_text is None:
            command = f"apply {rule_name}."
        else:
            command = f"Goal {goal_text}.\napply {rule_name}."

        answer, diagnostics = self._rule_aux_file.transient_goals(command)
        failed = any(diagnostic.severity == 1 for diagnostic in diagnostics)
        if answer is not None and getattr(answer, "error", None) is not None:
            failed = True
        if failed:
            rule.status = RuleStatus.INAPPLICABLE
            rule.error = (
                answer.error if answer is not None and answer.error is not None else None
            )
        return rule

    test_induction_rule = check_induction_rule
