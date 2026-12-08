from coqpyt.coq.rule_query import RuleQueryMixin
from coqpyt.coq.structs import RuleStatus, parse_induction_rules


MUTUAL_RULES = """tree_ind:
  forall P : tree -> Prop,
  P leaf -> (forall f : forest, P (node f)) -> forall t : tree, P t
tree_mut_ind:
  forall (P : tree -> Prop) (P0 : forest -> Prop),
  P leaf ->
  (forall f : forest, P0 f -> P (node f)) ->
  P0 nil ->
  (forall t : tree, P t -> forall f : forest, P0 f -> P0 (cons t f)) ->
  forall t : tree, P t
forest_mut_ind:
  forall (P : tree -> Prop) (P0 : forest -> Prop),
  P leaf ->
  (forall f : forest, P0 f -> P (node f)) ->
  P0 nil ->
  (forall t : tree, P t -> forall f : forest, P0 f -> P0 (cons t f)) ->
  forall f : forest, P0 f
forest_ind:
  forall P : forest -> Prop,
  P nil ->
  (forall (t : tree) (f : forest), P f -> P (cons t f)) ->
  forall f : forest, P f
"""


class _Info(object):
    severity = 3


class _Error(object):
    severity = 1


class _FakeAux(object):
    def __init__(self):
        self._transient_result = (None, [])

    def query(self, command, keyword, search):
        if command.startswith("Print tree"):
            return (
                "Inductive tree : Set := leaf : tree | node : forest -> tree\n"
                "with forest : Set := nil : forest | cons : tree -> forest -> forest.",
                [_Info()],
            )
        if command.startswith("Search (forall P : tree -> Prop"):
            return MUTUAL_RULES, [_Info()]
        if command.startswith("Search (forall P : forest -> Prop"):
            return (
                "forest_ind:\n"
                "  forall P : forest -> Prop,\n"
                "  P nil -> (forall (t : tree) (f : forest), P f -> P (cons t f)) ->\n"
                "  forall f : forest, P f",
                [_Info()],
            )
        if command.startswith("Check tree_ind"):
            return (
                "tree_ind : forall P : tree -> Prop, P leaf -> "
                "(forall f : forest, P (node f)) -> forall t : tree, P t",
                [_Info()],
            )
        if command.startswith("Check rose_ind"):
            return (
                "The reference rose_ind was not found in the current environment.",
                [_Error()],
            )
        return None, []

    def transient_goals(self, command):
        return self._transient_result


class _Query(RuleQueryMixin):
    def __init__(self, aux):
        self.aux = aux

    @property
    def _rule_aux_file(self):
        return self.aux

    @property
    def in_proof(self):
        return False


def test_parse_one_sided_and_mutual_rules():
    rules = parse_induction_rules(MUTUAL_RULES)
    tree_ind = rules["tree_ind"]
    tree_mut = rules["tree_mut_ind"]

    assert tree_ind.member == "tree"
    assert tree_ind.members == ["tree"]
    assert tree_ind.is_mutual is False
    assert tree_ind.induction_hypotheses == []

    assert tree_mut.member == "tree"
    assert tree_mut.members == ["tree", "forest"]
    assert tree_mut.is_mutual is True
    assert "P0 f" in tree_mut.induction_hypotheses
    assert "P t" in tree_mut.induction_hypotheses
    assert tree_mut.induction_hypothesis_members == ["forest", "tree"]


def test_family_query_and_missing_rule_are_distinct():
    query = _Query(_FakeAux())
    rules = query.get_induction_rules("tree")

    assert rules.names == [
        "tree_ind",
        "tree_mut_ind",
        "forest_mut_ind",
        "forest_ind",
    ]
    assert rules["tree_ind"].available

    missing = query.get_induction_rule("rose_ind")
    assert missing.status == RuleStatus.MISSING
    assert missing.missing

    assert query.get_induction_rule("tree_ind").available


def test_found_rule_can_be_inapplicable_to_a_goal():
    aux = _FakeAux()
    aux._transient_result = (None, [_Error()])
    query = _Query(aux)

    checked = query.check_induction_rule(
        "tree_ind", goal="forall f : forest, True"
    )
    assert checked.status == RuleStatus.INAPPLICABLE
    assert checked.inapplicable
