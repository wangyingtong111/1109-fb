import pytest

from yarl import URL


MIXED_QUERY = "k=old&flag&k=next&empty=&raw=%78"


def test_update_query_at_preserves_unselected_wire_items() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}#part", encoded=True)

    updated = url.update_query_at(2, "new")

    assert updated.raw_query_string == "k=old&flag&k=new&empty=&raw=%78"
    assert updated.fragment == "part"
    assert updated.query.getall("k") == ["old", "new"]
    assert updated.query["flag"] == ""
    assert updated.query["empty"] == ""
    assert updated.query["raw"] == "x"


def test_update_query_at_keeps_trailing_empty_separator() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}&#part", encoded=True)

    updated = url.update_query_at(2, "new")

    assert updated.raw_query_string == "k=old&flag&k=new&empty=&raw=%78&"
    assert updated.fragment == "part"


def test_update_query_at_keeps_inner_empty_separator() -> None:
    url = URL(
        "https://example.test/?k=old&&k=next&empty=&raw=%78#part", encoded=True
    )

    updated = url.update_query_at(1, "new")

    assert updated.raw_query_string == "k=old&&k=new&empty=&raw=%78"
    assert updated.fragment == "part"


def test_update_query_at_deletes_by_position() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}#part", encoded=True)

    updated = url.update_query_at(2, None)

    assert updated.raw_query_string == "k=old&flag&empty=&raw=%78"
    assert updated.fragment == "part"
    assert updated.query.getall("k") == ["old"]


def test_update_query_at_deletion_keeps_trailing_empty_separator() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}&#part", encoded=True)

    updated = url.update_query_at(2, None)

    assert updated.raw_query_string == "k=old&flag&empty=&raw=%78&"
    assert updated.fragment == "part"


def test_update_query_at_negative_index() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}", encoded=True)

    updated = url.update_query_at(-1, "new")

    assert updated.raw_query_string == "k=old&flag&k=next&empty=&raw=new"


def test_update_query_at_keeps_selected_raw_key() -> None:
    url = URL("https://example.test/?%6B=old&flag", encoded=True)

    updated = url.update_query_at(0, "new")

    assert updated.raw_query_string == "%6B=new&flag"
    assert updated.query["k"] == "new"


def test_update_query_at_keeps_join_path() -> None:
    url = URL("\\\\x\\hello?q=0#f")

    updated = url.update_query_at(0, 1)

    assert (
        str(URL("http://example.org/foo/bar").join(updated))
        == "http://x/hello?q=1#f"
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("a b", "a+b", id="string"),
        pytest.param(2, "2", id="int"),
    ],
)
def test_update_query_at_uses_query_value_encoding(
    value: str | int, expected: str
) -> None:
    url = URL("https://example.test/?a%5B%5D=old&flag", encoded=True)

    updated = url.update_query_at(0, value)

    assert updated.raw_query_string == f"a%5B%5D={expected}&flag"


@pytest.mark.parametrize(
    ("index", "exc_type"),
    [
        pytest.param("1", TypeError, id="string index"),
        pytest.param(True, TypeError, id="bool index"),
        pytest.param(5, IndexError, id="past end"),
        pytest.param(-6, IndexError, id="before start"),
    ],
)
def test_update_query_at_rejects_invalid_index(
    index: object, exc_type: type[Exception]
) -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}", encoded=True)

    with pytest.raises(exc_type):
        url.update_query_at(index, "new")  # type: ignore[arg-type]


def test_update_query_param_second_occurrence() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}#part", encoded=True)

    updated = url.update_query_param("k", "new", occurrence=1)

    assert updated.raw_query_string == "k=old&flag&k=new&empty=&raw=%78"
    assert updated.fragment == "part"


def test_update_query_param_matches_decoded_key() -> None:
    url = URL("https://example.test/?%6B=old&flag", encoded=True)

    updated = url.update_query_param("k", "new")

    assert updated.raw_query_string == "%6B=new&flag"


def test_update_query_param_negative_occurrence() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}", encoded=True)

    updated = url.update_query_param("k", "new", occurrence=-1)

    assert updated.raw_query_string == "k=old&flag&k=new&empty=&raw=%78"


def test_update_query_param_deletes_occurrence() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}#part", encoded=True)

    updated = url.update_query_param("k", None, occurrence=1)

    assert updated.raw_query_string == "k=old&flag&empty=&raw=%78"
    assert updated.fragment == "part"


@pytest.mark.parametrize(
    ("name", "occurrence", "exc_type"),
    [
        pytest.param(1, 0, TypeError, id="non-string name"),
        pytest.param("k", "1", TypeError, id="non-int occurrence"),
        pytest.param("k", True, TypeError, id="bool occurrence"),
        pytest.param("k", 2, IndexError, id="past end"),
        pytest.param("k", -3, IndexError, id="before start"),
        pytest.param("missing", 0, IndexError, id="missing name"),
    ],
)
def test_update_query_param_rejects_invalid_selection(
    name: object, occurrence: object, exc_type: type[Exception]
) -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}", encoded=True)

    with pytest.raises(exc_type):
        url.update_query_param(  # type: ignore[arg-type]
            name, "new", occurrence=occurrence
        )


def test_update_query_still_updates_by_current_contract() -> None:
    url = URL(f"https://example.test/?{MIXED_QUERY}#part", encoded=True)

    updated = url.update_query(k="new")

    assert updated.raw_query_string == "k=new&flag=&empty=&raw=x"
    assert updated.fragment == "part"
