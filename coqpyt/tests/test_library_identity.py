from coqpyt.coq.context import FileContext
from coqpyt.coq.proof_file import _AuxFile
from coqpyt.coq.structs import Step, Term, TermType


def make_project(root, lemma):
    root.mkdir()
    (root / "_CoqProject").write_text("-R . Shared\n", encoding="utf-8")
    (root / "Dep.v").write_text("Definition marker := 0.\n", encoding="utf-8")
    (root / "Aux.v").write_text(
        "Require Import Shared.Dep.\n"
        f"Lemma same_name : {lemma}.\n"
        "Proof. auto. Qed.\n",
        encoding="utf-8",
    )
    (root / "Main.v").write_text(
        "Require Import Shared.Aux.\n", encoding="utf-8"
    )
    return root / "Aux.v"


def identity(project_root, source_file):
    return _AuxFile.get_library_identity(
        "Shared.Aux",
        str(source_file),
        coq_lsp_options=("-R", str(project_root), "Shared"),
        workspace=str(project_root),
    )


def test_same_logical_library_has_distinct_project_identity(tmp_path):
    source_a = make_project(tmp_path / "a", "forall A (l:list A), l ++ [] = l")
    source_b = make_project(
        tmp_path / "b", "forall A B (l:list A), B -> l ++ [] = l"
    )

    _, root_a, id_a = identity(tmp_path / "a", source_a)
    _, root_b, id_b = identity(tmp_path / "b", source_b)

    assert root_a != root_b
    assert id_a != id_b


def test_identity_changes_only_for_local_dependencies(tmp_path):
    project = tmp_path / "project"
    source = make_project(project, "forall A (l:list A), l ++ [] = l")
    _, _, initial = identity(project, source)

    (project / "Main.v").write_text(
        "(* main proof edit *)\nRequire Import Shared.Aux.\n", encoding="utf-8"
    )
    _, _, after_main_edit = identity(project, source)
    assert after_main_edit == initial

    (project / "Dep.v").write_text(
        "Definition marker := 1.\n", encoding="utf-8"
    )
    _, _, after_dependency_edit = identity(project, source)
    assert after_dependency_edit != after_main_edit


def test_add_library_replaces_a_stale_logical_name(tmp_path):
    project_a = tmp_path / "a"
    project_b = tmp_path / "b"
    source_a = make_project(project_a, "forall A (l:list A), l ++ [] = l")
    source_b = make_project(
        project_b, "forall A B (l:list A), B -> l ++ [] = l"
    )
    term_a = Term(
        Step("Lemma same_name : True.", "Lemma same_name : True.", None),
        TermType.LEMMA,
        str(source_a),
        ["Shared", "Aux"],
    )
    term_b = Term(
        Step("Lemma same_name : False.", "Lemma same_name : False.", None),
        TermType.LEMMA,
        str(source_b),
        ["Shared", "Aux"],
    )

    context = FileContext("mock.v")
    context.add_library(
        "Shared.Aux",
        {"Shared.Aux.same_name": term_a, "same_name": term_a},
        identity="a",
        source=str(source_a),
    )
    context.add_library(
        "Shared.Aux",
        {"Shared.Aux.same_name": term_b, "same_name": term_b},
        identity="b",
        source=str(source_b),
    )

    assert context.get_term("Shared.Aux.same_name") is term_b
    assert context.get_library_source("Shared.Aux") == str(source_b)
