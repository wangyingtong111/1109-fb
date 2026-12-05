import pickle

from yarl import URL


class _JoinCache:
    """A small join cache keyed on the base and reference keys."""

    def __init__(self) -> None:
        self._store: dict[tuple[object, object], URL] = {}
        self.hits = 0
        self.misses = 0

    def join(self, base: URL, ref: URL) -> URL:
        key = (base.join_base_key(), ref.join_ref_key())
        if key in self._store:
            self.hits += 1
            return self._store[key]
        self.misses += 1
        result = base.join(ref)
        self._store[key] = result
        return result


def test_join_base_key_components() -> None:
    base = URL("http://host.example/dir/a.html?base=one#frag")
    assert base.join_base_key() == (
        "http",
        "host.example",
        "/dir/a.html",
        "base=one",
        0,
        base._mode,
    )


def test_join_base_key_ignores_fragment() -> None:
    base = URL("http://host.example/dir/a.html?base=one#frag")
    other = URL("http://host.example/dir/a.html?base=one#other")
    assert base.join_base_key() == other.join_base_key()


def test_join_ref_key_components() -> None:
    ref = URL("http:g")
    assert ref.join_ref_key() == (
        "http",
        "g",
        "",
        "",
        "",
        0,
        ref._mode,
        "g",
        True,
    )


def test_join_ref_key_without_join_path() -> None:
    ref = URL("rel/page.html")
    assert ref.join_ref_key() == (
        "",
        "",
        "rel/page.html",
        "",
        "",
        0,
        ref._mode,
        None,
        False,
    )


def test_relative_path_reuses_same_directory() -> None:
    base_one = URL("http://host.example/dir/a.html?base=one")
    base_two = URL("http://host.example/dir/b.html?base=two")
    ref = URL("rel/page.html")

    joined_one = base_one.join(ref)
    joined_two = base_two.join(ref)
    assert joined_one == joined_two

    # The joined output only reads the shared directory, so caching on the
    # directory portion of the base key reuses the result.
    dir_one = base_one.with_name("")
    dir_two = base_two.with_name("")
    assert dir_one.join_base_key() == dir_two.join_base_key()
    cache = _JoinCache()
    assert cache.join(dir_one, ref) == joined_one
    assert cache.join(dir_two, ref) == joined_one
    assert cache.hits == 1
    assert cache.misses == 1


def test_fragment_reference_keeps_each_base_path_and_query() -> None:
    base_one = URL("http://host.example/dir/a.html?base=one")
    base_two = URL("http://host.example/dir/b.html?base=two")
    ref = URL("#only-fragment")

    joined_one = base_one.join(ref)
    joined_two = base_two.join(ref)
    assert joined_one != joined_two
    assert str(joined_one) == (
        "http://host.example/dir/a.html?base=one#only-fragment"
    )
    assert str(joined_two) == (
        "http://host.example/dir/b.html?base=two#only-fragment"
    )

    assert base_one.join_base_key() != base_two.join_base_key()
    cache = _JoinCache()
    cache.join(base_one, ref)
    cache.join(base_two, ref)
    assert cache.hits == 0
    assert cache.misses == 2


def test_same_text_scheme_relative_and_absolute_do_not_alias() -> None:
    short = URL("file:page.html")
    full = URL("file:///page.html")
    assert str(short) == str(full)
    assert short == full
    assert hash(short) == hash(full)
    assert short.join_ref_key() != full.join_ref_key()

    base = URL("file:///dir/index.html")
    short_result = base.join(short)
    full_result = base.join(full)
    assert short_result != full_result
    assert str(short_result) == "file:///dir/page.html"
    assert str(full_result) == "file:///page.html"

    cache = _JoinCache()
    assert cache.join(base, short) == short_result
    assert cache.join(base, full) == full_result
    assert cache.join(base, short) == short_result
    assert cache.join(base, full) == full_result
    assert cache.hits == 2
    assert cache.misses == 2


def test_absolute_reference_key_follows_compatibility_mode() -> None:
    parts = dict(scheme="http", host="example.com", path="/page.html")
    whatwg_ref = URL.build(**parts)
    rfc_ref = URL.build(**parts, mode="rfc")
    # The stored components are identical; only the mode separates them,
    # and __eq__/__hash__ ignore that difference.
    assert whatwg_ref == rfc_ref
    assert hash(whatwg_ref) == hash(rfc_ref)
    assert whatwg_ref.join_ref_key() != rfc_ref.join_ref_key()

    whatwg_base = URL("http://example.com/dir/index.html")
    rfc_base = URL("http://example.com/dir/index.html", mode="rfc")
    whatwg_short = URL("http:page.html")
    rfc_short = URL("http:page.html", mode="rfc")
    whatwg_result = whatwg_base.join(whatwg_short)
    rfc_result = rfc_base.join(rfc_short)
    assert str(whatwg_result) == "http://example.com/dir/page.html"
    assert str(rfc_result) == "http:page.html"
    assert whatwg_short.join_ref_key() != rfc_short.join_ref_key()
    assert whatwg_base.join_base_key() != rfc_base.join_base_key()

    cache = _JoinCache()
    cache.join(whatwg_base, whatwg_short)
    cache.join(rfc_base, rfc_short)
    assert cache.hits == 0
    assert cache.misses == 2


def test_explicit_empty_query_differs_from_missing_query() -> None:
    empty_query = URL("http://host.example/path?")
    no_query = URL("http://host.example/path")
    assert str(empty_query) != str(no_query)
    assert empty_query != no_query
    assert empty_query.join_base_key() != no_query.join_base_key()
    assert empty_query.join_ref_key() != no_query.join_ref_key()

    base = URL("http://host.example/dir/index.html")
    empty_result = base.join(empty_query)
    missing_result = base.join(no_query)
    assert str(empty_result) == "http://host.example/path?"
    assert str(missing_result) == "http://host.example/path"


def test_query_and_fragment_changes_keep_join_identity() -> None:
    ref = URL("http:g")
    with_query = ref.with_query({"a": "1"})
    with_fragment = ref.with_fragment("frag")

    assert with_query.join_ref_key()[7] == "g"
    assert with_fragment.join_ref_key()[7] == "g"
    assert with_query.join_ref_key()[8] is True
    assert with_fragment.join_ref_key()[8] is True

    original = ref.join_ref_key()
    fragmented = with_fragment.join_ref_key()
    changed = tuple(
        index
        for index, (left, right) in enumerate(zip(original, fragmented))
        if left != right
    )
    assert changed == (4,)

    base = URL("http://example.com/dir/index.html")
    cache = _JoinCache()
    cache.join(base, ref)
    cache.join(base, with_query)
    cache.join(base, with_fragment)
    cache.join(base, ref)
    assert cache.hits == 1
    assert cache.misses == 3


def test_join_keys_survive_pickle_roundtrip() -> None:
    base = URL("http://host.example/dir/a.html?base=one#frag")
    ref = URL("http:g").with_query({"a": "1"})

    restored_base = pickle.loads(pickle.dumps(base))
    restored_ref = pickle.loads(pickle.dumps(ref))
    assert str(restored_base) == str(base)
    assert str(restored_ref) == str(ref)
    assert restored_base.join_base_key() == base.join_base_key()
    assert restored_ref.join_ref_key() == ref.join_ref_key()

    cache = _JoinCache()
    assert cache.join(base, ref) == cache.join(restored_base, restored_ref)
    assert cache.hits == 1
    assert cache.misses == 1


def test_join_keys_are_hashable_tuples() -> None:
    base = URL("http://host.example/dir/index.html")
    ref = URL("rel/page.html")
    assert isinstance(base.join_base_key(), tuple)
    assert isinstance(ref.join_ref_key(), tuple)
    hash(base.join_base_key())
    hash(ref.join_ref_key())


def test_equal_key_pairs_produce_equal_join_outputs() -> None:
    base_values = (
        "http://h.example/d/a.html?b=1#f",
        "http://h.example/d/b.html?b=2",
        "https://h.example/d/a?x",
        "file:///d/a.html",
        "sc://u:p@h:8080/a/b/c",
    )
    ref_values = (
        "rel/page.html",
        "#frag",
        "?q",
        "?",
        "//other.host/x",
        "http:g",
        "file:page.html",
        "file:///page.html",
    )
    for mode in ("whatwg", "rfc"):
        outputs: dict[tuple[object, object], str] = {}
        for base_value in base_values:
            base = URL(base_value, mode=mode)
            for ref_value in ref_values:
                ref = URL(ref_value, mode=mode)
                try:
                    joined = str(base.join(ref))
                except ValueError:
                    joined = "ValueError"
                key = (base.join_base_key(), ref.join_ref_key())
                if key in outputs:
                    assert outputs[key] == joined
                else:
                    outputs[key] = joined
