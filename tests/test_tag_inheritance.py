"""Three-state tag inheritance, clearing and local replacement across mounts.

These tests pin the partner-API documentation grouping contract described by
the ``critical-ninja-05`` case:

* an undeclared operation inherits the tags of its concrete mount chain;
* an explicit ``tags=[]`` clears the inherited group (at the leaf or at an
  intermediate mount) and is preserved through compilation/cloning;
* non-empty declarations replace at ``add_router(tags=...)`` mount edges and
  extend at ``Router(tags=...)`` layers, with stable author order and
  de-duplication by tag name;
* the same shared router/operation mounted under several parents or services
  resolves independently per mount, so one document generation never borrows
  another mount's ordering;
* resolution traces name the real mount path and the callable entry and the
  OpenAPI document share the same compiled declaration.
"""

import pytest

from ninja import NinjaAPI, Router
from ninja.router import (
    TagLayer,
    dedupe_tags,
    resolve_operation_tags,
    resolve_tag_chain,
)
from ninja.testing import TestClient


def schema_tags(api: NinjaAPI, path: str, method: str = "get"):
    spec = api.get_openapi_schema(path_prefix="")
    return spec["paths"][path][method].get("tags", [])


def build_archive_child() -> Router:
    """A shared child router with an inherited, a cleared and an own-tag op."""
    child = Router()

    @child.get("/inherited")
    def inherited_op(request):
        return {"case": "inherited"}

    @child.get("/detached", tags=[])
    def detached_op(request):
        return {"case": "detached"}

    @child.get("/labeled", tags=["Audit"])
    def labeled_op(request):
        return {"case": "labeled"}

    return child


def probe_run(clear: bool, path_prefix: str = "") -> list:
    """Mirror the controlling ninja-05 probe ``run(clear)`` helper."""
    api = NinjaAPI(urls_namespace=f"tag-probe-{clear}-{path_prefix or 'root'}")
    router = Router()
    tags = [] if clear else None

    @router.get("/r", tags=tags)
    def action(request):
        return 1

    api.add_router("/app", router, tags=["Archive"])
    spec = api.get_openapi_schema(path_prefix=path_prefix)
    route = next(iter(spec["paths"].values()))["get"]
    return route.get("tags", [])


def test_controlling_probe_inherit_and_explicit_clear():
    # The exact assertions of probes/ninja-05.py in post-fix form.
    assert probe_run(False) == ["Archive"]
    assert probe_run(True) == []
    assert [probe_run(False), probe_run(True)] == [["Archive"], []]


def test_controlling_probe_works_with_api_path_prefix():
    # The author probe passes path_prefix='/api' and reads the first path.
    assert probe_run(False, "/api") == ["Archive"]
    assert probe_run(True, "/api") == []


def test_archive_and_insights_services_keep_their_own_documents():
    child = build_archive_child()

    archive = NinjaAPI(urls_namespace="tag-archive-service")
    archive.add_router("/archive", child, tags=["Archive"])
    assert schema_tags(archive, "/archive/inherited") == ["Archive"]
    assert schema_tags(archive, "/archive/detached") == []
    assert schema_tags(archive, "/archive/labeled") == ["Audit"]

    insights = NinjaAPI(urls_namespace="tag-insights-service")
    insights.add_router("/insights", child, tags=["Insights"])
    assert schema_tags(insights, "/insights/inherited") == ["Insights"]
    assert schema_tags(insights, "/insights/detached") == []
    assert schema_tags(insights, "/insights/labeled") == ["Audit"]

    # The original Archive document is unchanged after the same router was
    # mounted under the Insights service.
    assert schema_tags(archive, "/archive/inherited") == ["Archive"]
    assert schema_tags(archive, "/archive/detached") == []
    assert schema_tags(archive, "/archive/labeled") == ["Audit"]


def test_same_router_mounted_twice_in_one_api_is_isolated():
    child = build_archive_child()
    api = NinjaAPI(urls_namespace="tag-double-mount")
    api.add_router("/archive", child, tags=["Archive"], url_name_prefix="archive")
    api.add_router("/insights", child, tags=["Insights"], url_name_prefix="insights")

    assert schema_tags(api, "/archive/inherited") == ["Archive"]
    assert schema_tags(api, "/insights/inherited") == ["Insights"]
    assert schema_tags(api, "/archive/detached") == []
    assert schema_tags(api, "/insights/detached") == []
    assert schema_tags(api, "/archive/labeled") == ["Audit"]
    assert schema_tags(api, "/insights/labeled") == ["Audit"]


def test_router_owned_tags_accumulate_in_chain_order():
    parent = Router(tags=["Shared", "Parent"])
    child = Router(tags=["Shared", "Child"])

    @child.get("/item")
    def item_op(request):
        return 1

    parent.add_router("/child", child)
    api = NinjaAPI(urls_namespace="tag-accumulate")
    api.add_router("/parent", parent)

    # Outer-to-inner declaration order is preserved; the repeated "Shared"
    # name is displayed once at its first occurrence.
    assert schema_tags(api, "/parent/child/item") == [
        "Shared",
        "Parent",
        "Child",
    ]


def test_extending_with_a_new_tag_dedups_same_names():
    directory = Router()
    business = Router(tags=["Archive", "Audit"])

    @business.get("/review")
    def review_op(request):
        return 1

    directory.add_router("/audit", business)
    api = NinjaAPI(urls_namespace="tag-extend-dedup")
    api.add_router("/archive", directory, tags=["Archive"])

    assert schema_tags(api, "/archive/audit/review") == ["Archive", "Audit"]


def test_mount_tags_replace_inherited_group():
    parent = Router(tags=["Parent"])
    child = Router()

    @child.get("/one")
    def one_op(request):
        return 1

    @parent.get("/direct")
    def direct_op(request):
        return 1

    parent.add_router("/second", child, tags=["One"])
    api = NinjaAPI(urls_namespace="tag-replace")
    api.add_router("/first", parent, tags=["Global"])

    # The nearest mount declaration is a local replacement, matching the
    # established inheritance_routers contract.
    assert schema_tags(api, "/first/second/one") == ["One"]
    # The parent router's own constructor tags are superseded by the mount
    # edge declaration for this top mount.
    assert schema_tags(api, "/first/direct") == ["Global"]


def test_middle_mount_clear_propagates_to_all_descendants():
    top = Router(tags=["Alpha", "Beta"])
    middle = Router()
    leaf = Router()

    @middle.get("/mid")
    def mid_op(request):
        return 1

    @leaf.get("/leaf")
    def leaf_op(request):
        return 1

    middle.add_router("/leaf", leaf)
    top.add_router("/cleared", middle, tags=[])
    api = NinjaAPI(urls_namespace="tag-middle-clear")
    api.add_router("/top", top)

    assert schema_tags(api, "/top/cleared/mid") == []
    assert schema_tags(api, "/top/cleared/leaf/leaf") == []


def test_leaf_own_tags_override_after_middle_clear():
    top = Router(tags=["Alpha", "Beta"])
    middle = Router()
    leaf = Router()

    @leaf.get("/owned", tags=["LeafOnly"])
    def owned_op(request):
        return 1

    middle.add_router("/leaf", leaf)
    top.add_router("/cleared", middle, tags=[])
    api = NinjaAPI(urls_namespace="tag-leaf-control")
    api.add_router("/top", top)

    # The middle is cleared, but the leaf controls its own tags.
    assert schema_tags(api, "/top/cleared/leaf/owned") == ["LeafOnly"]


def test_three_leaf_states_in_two_doc_versions():
    shared = Router()

    @shared.get("/item")
    def shared_item(request):
        return {"ok": True}

    # Version 1 tree: top declares two defaults; one middle mount clears;
    # leaves either stay silent or declare their own tags.
    top = Router(tags=["Alpha", "Beta"])
    cleared_mid = Router()
    plain_leaf = Router()
    own_leaf = Router()

    @plain_leaf.get("/plain")
    def plain_op(request):
        return 1

    @own_leaf.get("/owned", tags=["LeafOwn"])
    def owned_op(request):
        return 1

    @cleared_mid.get("/mid")
    def mid_op(request):
        return 1

    cleared_mid.add_router("/plain", plain_leaf)
    cleared_mid.add_router("/owned", own_leaf)
    top.add_router("/cleared", cleared_mid, tags=[])
    top.add_router("/shared", shared)

    api_v1 = NinjaAPI(urls_namespace="tag-version-one")
    api_v1.add_router("/v1", top)
    spec_v1 = api_v1.get_openapi_schema(path_prefix="")

    # 1) No extra declaration along the branch: the two top defaults inherit
    #    in their declared order.
    assert spec_v1["paths"]["/v1/shared/item"]["get"]["tags"] == ["Alpha", "Beta"]
    # 2) Explicit clear at the middle: direct op and descendant leaf lose all
    #    ancestor groups.
    assert spec_v1["paths"]["/v1/cleared/mid"]["get"].get("tags", []) == []
    assert spec_v1["paths"]["/v1/cleared/plain/plain"]["get"].get("tags", []) == []
    # 3) Leaf own declaration survives the middle clear as an override.
    assert spec_v1["paths"]["/v1/cleared/owned/owned"]["get"]["tags"] == ["LeafOwn"]

    # Version 2 / another top: the same two defaults keep their order and no
    # clearing happens.
    default_top = Router(tags=["Alpha", "Beta"])

    @default_top.get("/kept")
    def kept_op(request):
        return 1

    api_v2 = NinjaAPI(urls_namespace="tag-version-two")
    api_v2.add_router("/v2", default_top)
    assert schema_tags(api_v2, "/v2/kept") == ["Alpha", "Beta"]


def test_ordering_is_resolved_per_mount_not_borrowed():
    ordered = Router()

    @ordered.get("/s")
    def ordered_op(request):
        return 1

    first = NinjaAPI(urls_namespace="tag-order-first")
    first.add_router("/a", ordered, tags=["Beta", "Alpha"])
    assert schema_tags(first, "/a/s") == ["Beta", "Alpha"]

    # The shared operation was already documented once; a later registration
    # under a different parent must use this mount's declaration order.
    second = NinjaAPI(urls_namespace="tag-order-second")
    second.add_router("/b", ordered, tags=["Alpha", "Beta"])
    assert schema_tags(second, "/b/s") == ["Alpha", "Beta"]

    # Re-generating the first document still reports its own ordering.
    assert schema_tags(first, "/a/s") == ["Beta", "Alpha"]


def test_declaration_lists_are_copied_and_never_mutated():
    mount_tags = ["Archive"]
    router_tags = ["Events"]
    leaf_clear: list[str] = []
    router = Router(tags=router_tags)

    @router.get("/a")
    def a_op(request):
        return 1

    @router.get("/b", tags=leaf_clear)
    def b_op(request):
        return 1

    api = NinjaAPI(urls_namespace="tag-no-mutation")
    api.add_router("/app", router, tags=mount_tags)
    spec = api.get_openapi_schema(path_prefix="")

    assert spec["paths"]["/app/a"]["get"]["tags"] == ["Archive"]
    assert spec["paths"]["/app/b"]["get"].get("tags", []) == []

    # Author-owned declarations and shared router state stay as declared.
    assert mount_tags == ["Archive"]
    assert router_tags == ["Events"]
    assert leaf_clear == []
    assert router.tags == ["Events"]
    template_a = router.path_operations["/a"].operations[0]
    template_b = router.path_operations["/b"].operations[0]
    assert template_a.tags is None
    assert template_b.tags == []


def test_sibling_directories_do_not_borrow_custom_groups():
    archive_dir = Router()
    insights_dir = Router()

    @archive_dir.get("/doc")
    def archive_doc(request):
        return 1

    @insights_dir.get("/doc")
    def insight_doc(request):
        return 1

    api = NinjaAPI(urls_namespace="tag-sibling-dirs")
    api.add_router("/archive", archive_dir, tags=["Archive"])
    api.add_router("/insights", insights_dir, tags=["Insights"])

    assert schema_tags(api, "/archive/doc") == ["Archive"]
    assert schema_tags(api, "/insights/doc") == ["Insights"]


def test_resolution_trace_points_at_real_mount_paths():
    top = Router(tags=["Alpha", "Beta"])
    middle = Router()
    leaf = Router()

    @leaf.get("/x")
    def x_op(request):
        return 1

    middle.add_router("/leaf", leaf)
    top.add_router("/clear", middle, tags=[])
    api = NinjaAPI(urls_namespace="tag-trace")
    api.add_router("/root", top)
    api.get_openapi_schema(path_prefix="")

    bound_by_template = {b.template: b for b in api._get_bound_routers()}
    middle_trace = bound_by_template[middle].explain_tags()
    assert middle_trace["mount_path"] == "/root/clear"
    states = {(layer["path"], layer["state"]) for layer in middle_trace["layers"]}
    assert ("/root", "extend") in states
    assert ("/root/clear", "clear") in states
    assert middle_trace["directory_tags"] == []

    leaf_trace = bound_by_template[leaf].explain_tags()
    assert leaf_trace["mount_path"] == "/root/clear/leaf"
    assert leaf_trace["directory_tags"] == []
    assert any(
        layer["state"] == "clear" and layer["path"] == "/root/clear"
        for layer in leaf_trace["layers"]
    )

    archive = Router()

    @archive.get("/y")
    def y_op(request):
        return 1

    api_archive = NinjaAPI(urls_namespace="tag-trace-archive")
    api_archive.add_router("/archive", archive, tags=["Archive"])
    api_archive.get_openapi_schema(path_prefix="")
    archive_bound = next(
        b for b in api_archive._get_bound_routers() if b.template is archive
    )
    archive_trace = archive_bound.explain_tags()
    assert archive_trace["mount_path"] == "/archive"
    assert archive_trace["directory_tags"] == ["Archive"]
    assert archive_trace["layers"][-1]["path"] == "/archive"
    assert archive_trace["layers"][-1]["state"] == "replace"


def test_callable_entry_and_docs_share_compiled_declaration():
    router = Router()

    @router.get("/inherited")
    def inherited_op(request):
        return {"ok": "inherited"}

    @router.get("/detached", tags=[])
    def detached_op(request):
        return {"ok": "detached"}

    api = NinjaAPI(urls_namespace="tag-callable-shared")
    api.add_router("/app", router, tags=["Archive"])
    client = TestClient(api)

    inherited_response = client.get("/app/inherited")
    detached_response = client.get("/app/detached")
    assert inherited_response.status_code == 200
    assert inherited_response.json() == {"ok": "inherited"}
    assert detached_response.status_code == 200
    assert detached_response.json() == {"ok": "detached"}

    spec = api.get_openapi_schema(path_prefix="")
    assert spec["paths"]["/app/inherited"]["get"]["tags"] == ["Archive"]
    assert "tags" not in spec["paths"]["/app/detached"]["get"]

    bound = next(b for b in api._get_bound_routers() if b.template is router)
    compiled = {
        operation.path: operation
        for path_view in bound.path_operations.values()
        for operation in path_view.operations
    }
    assert compiled["/inherited"].tags == ["Archive"]
    assert compiled["/detached"].tags == []


def test_pure_resolver_tri_state_semantics():
    assert dedupe_tags(["A", "A", "B", "A", "C"]) == ["A", "B", "C"]

    chain = [
        TagLayer("/", "mount", ["A", "B"]),
        TagLayer("/dir", "router", ["B", "C"]),
        TagLayer("/dir/audit", "mount", []),
        TagLayer("/dir/audit/leaf", "router", ["D"]),
    ]
    assert resolve_tag_chain(chain) == ["D"]

    replace_chain = [
        TagLayer("/", "router", ["A"]),
        TagLayer("/mnt", "mount", ["B", "B", "C"]),
    ]
    assert resolve_tag_chain(replace_chain) == ["B", "C"]

    assert resolve_operation_tags(["Archive"], None) == ["Archive"]
    assert resolve_operation_tags(["Archive"], []) == []
    assert resolve_operation_tags(["Archive"], ["Audit", "Audit"]) == ["Audit"]
    # The returned lists are fresh copies, not aliases of the inputs.
    source = ["Archive"]
    resolved = resolve_operation_tags(source, None)
    assert resolved == source and resolved is not source


def test_invalid_mount_tags_error_names_real_mount_path():
    from ninja.errors import ConfigError

    api = NinjaAPI(urls_namespace="tag-bad-mount")
    router = Router()

    @router.get("/r")
    def r_op(request):
        return 1

    api.add_router("/archive", router, tags="Archive")  # type: ignore[arg-type]
    with pytest.raises(ConfigError, match="/archive"):
        api.get_openapi_schema(path_prefix="")


def test_invalid_operation_tags_error_names_real_route_path():
    from ninja.errors import ConfigError

    router = Router()

    @router.get("/audit", tags=123)  # type: ignore[arg-type]
    def audit_op(request):
        return 1

    api = NinjaAPI(urls_namespace="tag-bad-operation")
    api.add_router("/archive", router, tags=["Archive"])
    with pytest.raises(ConfigError, match="/archive/audit"):
        api.get_openapi_schema(path_prefix="")


def test_non_string_tag_entry_error_names_path_and_index():
    from ninja.errors import ConfigError

    api = NinjaAPI(urls_namespace="tag-bad-entry")
    router = Router(tags=["ok", 7])
    api.add_router("/events", router)

    with pytest.raises(ConfigError, match="/events"):
        api.get_openapi_schema(path_prefix="")
