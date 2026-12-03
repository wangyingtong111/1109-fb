from django.http import HttpResponse, StreamingHttpResponse

from ninja import NinjaAPI, Status
from ninja.testing import TestClient


api = NinjaAPI(urls_namespace="response-composition")


@api.get("/receipts")
def receipts(request, response: HttpResponse):
    response["Review-Id"] = "R7"
    response["Retry-After"] = "8"
    response["Marker"] = "controlled"
    response["Staged"] = "preview"

    result = HttpResponse(status=204)
    result["Retry-After"] = "13"
    result["Staged"] = "preview"
    return result


@api.get("/receipts-no-preview")
def receipts_no_preview(request, response: HttpResponse):
    response["Review-Id"] = "R7"
    response["Retry-After"] = "8"
    response["Staged"] = "preview"

    result = HttpResponse(status=204)
    result["Retry-After"] = "13"
    return result


@api.get("/native-wins")
def native_wins(request, response: HttpResponse):
    response["Content-Type"] = "application/json"
    response["Content-Disposition"] = 'attachment; filename="temporary.json"'
    response["Review-Id"] = "temporary"

    result = HttpResponse(status=204, content_type="application/pdf")
    result["Content-Disposition"] = 'attachment; filename="final.pdf"'
    return result


@api.get("/delete-cookie")
def delete_cookie(request, response: HttpResponse):
    response.set_cookie("session", "temporary")
    result = HttpResponse(status=204)
    result.delete_cookie("session")
    return result


@api.get("/delete-header")
def delete_header(request, response: HttpResponse):
    response["Review-Id"] = "R7"
    result = HttpResponse(status=204)
    result["Review-Id"] = "temporary"
    del result["Review-Id"]
    return result


@api.get("/legacy")
def legacy(request):
    result = HttpResponse(status=204)
    result["Review-Id"] = "native"
    return result


@api.get("/legacy-with-arg")
def legacy_with_arg(request, response: HttpResponse):
    response["Review-Id"] = "temporary"
    response.disable_composition()
    return HttpResponse(status=204)


@api.get("/empty-structured", response={204: None})
def empty_structured(request, response: HttpResponse):
    response["Review-Id"] = "R7"
    return Status(204, None)


@api.get("/stream")
def stream(request, response: HttpResponse):
    response["Review-Id"] = "R7"

    def body():
        yield "preview"

    return StreamingHttpResponse(body(), status=204)


client = TestClient(api)


def test_native_response_gets_receipt_metadata():
    response = client.get("/receipts")
    assert response.status_code == 204
    assert response.content == b""
    assert response["Review-Id"] == "R7"
    assert response["Retry-After"] == "13"
    assert response["Marker"] == "controlled"
    assert response["Staged"] == "preview"


def test_absent_representation_metadata_is_not_resurrected():
    response = client.get("/receipts-no-preview")
    assert response.status_code == 204
    assert response.content == b""
    assert response["Review-Id"] == "R7"
    assert response["Retry-After"] == "13"
    assert "Staged" not in response._response.headers


def test_native_representation_wins():
    response = client.get("/native-wins")
    assert response.status_code == 204
    assert response["Content-Type"] == "application/pdf"
    assert response["Content-Disposition"] == 'attachment; filename="final.pdf"'
    assert response["Review-Id"] == "temporary"


def test_native_cookie_deletion_wins():
    response = client.get("/delete-cookie")
    cookie = response.cookies.get("session")
    assert cookie
    assert cookie["max-age"] == 0


def test_native_header_deletion_is_final():
    response = client.get("/delete-header")
    assert "Review-Id" not in response._response.headers


def test_legacy_route_is_untouched():
    response = client.get("/legacy")
    assert response.status_code == 204
    assert response["Review-Id"] == "native"


def test_route_can_disable_composition():
    response = client.get("/legacy-with-arg")
    assert response.status_code == 204
    assert "Review-Id" not in response._response.headers


def test_structured_empty_response_is_not_rendered():
    response = client.get("/empty-structured")
    assert response.status_code == 204
    assert response.content == b""
    assert response["Review-Id"] == "R7"


def test_native_stream_keeps_body_and_receipts():
    response = client.get("/stream")
    assert response.status_code == 204
    assert response.content == b"preview"
    assert response["Review-Id"] == "R7"
