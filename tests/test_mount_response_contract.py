"""
Mount-level response contracts.

The same router template can be mounted twice with different response rules:
a mount may override the serialization kwargs (e.g. ``by_alias``) and the
status-code -> schema contract without copying the router or mutating it.
Overrides are per mount, reach nested routers, merge per status code and stay
consistent between runtime responses and the OpenAPI view.
"""

from ninja import Field, NinjaAPI, Router, Schema, Status
from ninja.constants import NOT_SET
from ninja.testing import TestClient


class CaseModel(Schema):
    # internal field name "code", external wire name "ref"
    code: str = Field(serialization_alias="ref")


class RefModel(Schema):
    ref: str


class ErrorModel(Schema):
    detail: str


def make_case_router():
    router = Router()

    @router.get("/case", response=CaseModel)
    def case_op(request):
        return CaseModel(code="C-1")

    return router


def test_same_router_mounted_with_different_alias_contracts():
    router = make_case_router()

    api = NinjaAPI(urls_namespace="case-alias")
    api.add_router("/v1", router, url_name_prefix="v1")
    api.add_router("/v2", router, url_name_prefix="v2", by_alias=True)
    client = TestClient(api)

    # V1 keeps its published contract: internal field name
    assert client.get("/v1/case").json() == {"code": "C-1"}
    # V2 serializes with the external alias
    assert client.get("/v2/case").json() == {"ref": "C-1"}

    # The template router is not mutated by either mount
    template_op = router.path_operations["/case"].operations[0]
    assert template_op.by_alias is False

    schema = api.get_openapi_schema(path_prefix="")
    v1_props = schema["paths"]["/v1/case"]["get"]["responses"][200]["content"][
        "application/json"
    ]["schema"]
    v2_props = schema["paths"]["/v2/case"]["get"]["responses"][200]["content"][
        "application/json"
    ]["schema"]
    # Both point at the same CaseModel component; alias only changes wire output
    assert v1_props == v2_props == {
        "$ref": "#/components/schemas/CaseModel"
    }


def test_mount_response_merges_status_codes_and_keeps_others():
    router = Router()

    @router.get("/case", response=CaseModel)
    def case_op(request, mode: str = "ok"):
        if mode == "accepted":
            return Status(202, {"ref": "R-9"})
        if mode == "bad":
            return Status(400, {"detail": "boom"})
        return CaseModel(code="C-1")

    api = NinjaAPI(urls_namespace="case-status")
    api.add_router(
        "/v2",
        router,
        url_name_prefix="v2",
        by_alias=True,
        response={202: RefModel, 400: ErrorModel},
    )
    client = TestClient(api)

    # Unspecified status keeps the operation's original contract
    assert client.get("/v2/case").json() == {"ref": "C-1"}

    accepted = client.get("/v2/case?mode=accepted")
    assert accepted.status_code == 202
    assert accepted.json() == {"ref": "R-9"}

    bad = client.get("/v2/case?mode=bad")
    assert bad.status_code == 400
    assert bad.json() == {"detail": "boom"}

    # The OpenAPI view lists the original 200 plus the mount-added codes
    schema = api.get_openapi_schema(path_prefix="")
    responses = schema["paths"]["/v2/case"]["get"]["responses"]
    assert set(responses) == {200, 202, 400}
    assert responses[202]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/RefModel"
    }
    assert responses[400]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorModel"
    }

    # The template still only knows its own published contract
    template_op = router.path_operations["/case"].operations[0]
    assert list(template_op.response_models) == [200]
    assert template_op.by_alias is False


def test_removing_mount_override_restores_scope_contract_without_reregistering():
    # Build once with the V2-style override, then build the registrations again
    # without it: the untouched template must fall back to its own contract.
    router = make_case_router()

    api = NinjaAPI(urls_namespace="case-toggle")
    api.add_router(
        "/v2",
        router,
        url_name_prefix="v2",
        by_alias=True,
        response={202: RefModel},
    )
    client = TestClient(api)
    assert client.get("/v2/case").json() == {"ref": "C-1"}

    # Drop the override and remount the same template (no router re-declaration)
    plain_api = NinjaAPI(urls_namespace="case-plain")
    plain_api.add_router("/v2", router, url_name_prefix="v2")
    plain_client = TestClient(plain_api)
    assert plain_client.get("/v2/case").json() == {"code": "C-1"}

    schema = plain_api.get_openapi_schema(path_prefix="")
    assert set(schema["paths"]["/v2/case"]["get"]["responses"]) == {200}


def test_mount_overrides_reach_nested_routers_without_mutating_templates():
    child = make_case_router()
    parent = Router()
    parent.add_router("/child", child, by_alias=True)

    api = NinjaAPI(urls_namespace="case-nested")
    api.add_router("/root", parent)
    client = TestClient(api)

    assert client.get("/root/child/case").json() == {"ref": "C-1"}

    # Nested child template stays unchanged and reusable with its own rules
    assert child.path_operations["/case"].operations[0].by_alias is False

    other_api = NinjaAPI(urls_namespace="case-nested-other")
    other_api.add_router("/else", child, url_name_prefix="else")
    other_client = TestClient(other_api)
    assert other_client.get("/else/case").json() == {"code": "C-1"}


def test_serialization_kwargs_inherit_through_grandchild_routers():
    class OptionalModel(Schema):
        required: str
        optional: str = "default"

    grandchild = Router()

    @grandchild.get("/item", response=OptionalModel)
    def item(request):
        return {"required": "x"}

    child = Router()
    child.add_router("/grand", grandchild)
    parent = Router()
    parent.add_router("/child", child)

    api = NinjaAPI(urls_namespace="case-grandchild")
    api.add_router("/root", parent, exclude_defaults=True)
    client = TestClient(api)

    # exclude_defaults flows all the way down to the grandchild operation
    assert client.get("/root/child/grand/item").json() == {"required": "x"}

    # Template stays on the published (non-excluding) contract
    plain_api = NinjaAPI(urls_namespace="case-grandchild-plain")
    plain_api.add_router("/root", parent, url_name_prefix="plain")
    plain_client = TestClient(plain_api)
    assert plain_client.get("/root/child/grand/item").json() == {
        "required": "x",
        "optional": "default",
    }


def test_operation_level_kwargs_win_over_mount_overrides():
    router = Router()

    @router.get("/case", response=CaseModel, by_alias=False)
    def case_op(request):
        return CaseModel(code="C-1")

    api = NinjaAPI(urls_namespace="case-op-wins")
    api.add_router("/v2", router, url_name_prefix="v2", by_alias=True)
    client = TestClient(api)

    # The operation explicitly asked for field names; the mount cannot override
    assert client.get("/v2/case").json() == {"code": "C-1"}


def test_unoverridden_routes_keep_inherited_behavior():
    router = Router()

    @router.get("/case", response=CaseModel)
    def case_op(request):
        return CaseModel(code="C-1")

    @router.get("/plain")
    def plain_op(request):
        return {"hello": "world"}

    api = NinjaAPI(urls_namespace="case-partial")
    api.add_router("/v2", router, url_name_prefix="v2", by_alias=True)
    client = TestClient(api)

    assert client.get("/v2/case").json() == {"ref": "C-1"}
    # Routes without a response schema behave exactly as before
    assert client.get("/v2/plain").json() == {"hello": "world"}


def test_mount_override_does_not_change_independent_api_using_same_router():
    router = make_case_router()

    api_v1 = NinjaAPI(version="1.0", urls_namespace="indep-v1")
    api_v1.add_router("/v1", router)

    api_v2 = NinjaAPI(version="2.0", urls_namespace="indep-v2")
    api_v2.add_router(
        "/v2", router, url_name_prefix="v2", by_alias=True, response={202: RefModel}
    )

    assert TestClient(api_v1).get("/v1/case").json() == {"code": "C-1"}
    assert TestClient(api_v2).get("/v2/case").json() == {"ref": "C-1"}

    v1_schema = api_v1.get_openapi_schema(path_prefix="")
    v2_schema = api_v2.get_openapi_schema(path_prefix="")
    assert set(v1_schema["paths"]["/v1/case"]["get"]["responses"]) == {200}
    assert set(v2_schema["paths"]["/v2/case"]["get"]["responses"]) == {200, 202}

    # Mount storage never writes onto the child template
    assert router.auth is NOT_SET
