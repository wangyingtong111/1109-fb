import asyncio
import gc
import json
from typing import Optional

import pytest
from django.http import HttpResponse
from django.test import AsyncRequestFactory
from django.test import Client as DjangoClient
from django.test import override_settings
from django.urls import get_resolver, path

from ninja import NinjaAPI, Schema, StreamItem
from ninja.streaming import JSONL, SSE, StreamFormat
from ninja.testing import TestAsyncClient, TestClient


class Item(Schema):
    name: str
    price: float = 0.0


# --- Sync JSONL ---

api = NinjaAPI()


@api.get("/jsonl/items", response=JSONL[Item])
def jsonl_items(request):
    for i in range(3):
        yield {"name": f"item-{i}", "price": float(i)}


@api.get("/sse/items", response=SSE[Item])
def sse_items(request):
    for i in range(3):
        yield {"name": f"item-{i}", "price": float(i)}


@api.post("/jsonl/echo", response=JSONL[Item])
def jsonl_echo(request):
    yield {"name": "posted", "price": 1.0}


@api.get("/jsonl/with-params/{item_id}", response=JSONL[Item])
def jsonl_with_params(request, item_id: int, q: str = "default"):
    yield {"name": f"item-{item_id}-{q}", "price": 0.0}


@api.get("/jsonl/with-headers", response=JSONL[Item])
def jsonl_with_headers(request, response: HttpResponse):
    response["X-Custom"] = "hello"
    response.set_cookie("session", "abc123")
    yield {"name": "with-headers", "price": 0.0}


client = TestClient(api)


class TestJSONLSync:
    def test_jsonl_basic(self):
        response = client.get("/jsonl/items")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/jsonl"
        lines = response.content.decode().strip().split("\n")
        assert len(lines) == 3
        for i, line in enumerate(lines):
            data = json.loads(line)
            assert data == {"name": f"item-{i}", "price": float(i)}

    def test_jsonl_validates_schema(self):
        """Each item is validated through Pydantic schema."""
        response = client.get("/jsonl/items")
        lines = response.content.decode().strip().split("\n")
        for line in lines:
            data = json.loads(line)
            # Should have both fields (price has default)
            assert "name" in data
            assert "price" in data


class TestSSESync:
    def test_sse_basic(self):
        response = client.get("/sse/items")
        assert response.status_code == 200
        assert response["Content-Type"] == "text/event-stream"
        content = response.content.decode()
        events = content.strip().split("\n\n")
        assert len(events) == 3
        for i, event in enumerate(events):
            assert event.startswith("data: ")
            data = json.loads(event[len("data: ") :])
            assert data == {"name": f"item-{i}", "price": float(i)}

    def test_sse_headers(self):
        response = client.get("/sse/items")
        assert response["Cache-Control"] == "no-cache"
        assert response["X-Accel-Buffering"] == "no"


class TestPostStreaming:
    def test_post_jsonl(self):
        response = client.post("/jsonl/echo")
        assert response.status_code == 200
        lines = response.content.decode().strip().split("\n")
        assert len(lines) == 1
        assert json.loads(lines[0]) == {"name": "posted", "price": 1.0}


class TestStreamingWithParams:
    def test_path_and_query_params(self):
        response = client.get("/jsonl/with-params/42?q=test")
        assert response.status_code == 200
        lines = response.content.decode().strip().split("\n")
        assert json.loads(lines[0]) == {"name": "item-42-test", "price": 0.0}


class TestStreamingHeaders:
    def test_temporal_response_headers(self):
        response = client.get("/jsonl/with-headers")
        assert response.status_code == 200
        assert response["X-Custom"] == "hello"
        assert "session" in response.cookies


# --- Async ---

async_api = NinjaAPI()


@async_api.get("/jsonl/items", response=JSONL[Item])
async def async_jsonl_items(request):
    for i in range(3):
        yield {"name": f"item-{i}", "price": float(i)}


@async_api.get("/sse/items", response=SSE[Item])
async def async_sse_items(request):
    for i in range(3):
        yield {"name": f"item-{i}", "price": float(i)}


@async_api.get("/jsonl/with-headers", response=JSONL[Item])
async def async_jsonl_with_headers(request, response: HttpResponse):
    response["X-Custom"] = "async-hello"
    response.set_cookie("token", "xyz")
    yield {"name": "async-headers", "price": 0.0}


async_client = TestAsyncClient(async_api)


@pytest.mark.asyncio
class TestAsyncJSONL:
    async def test_async_jsonl(self):
        response = await async_client.get("/jsonl/items")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/jsonl"
        lines = response.content.decode().strip().split("\n")
        assert len(lines) == 3
        for i, line in enumerate(lines):
            data = json.loads(line)
            assert data == {"name": f"item-{i}", "price": float(i)}


@pytest.mark.asyncio
class TestAsyncSSE:
    async def test_async_sse(self):
        response = await async_client.get("/sse/items")
        assert response.status_code == 200
        assert response["Content-Type"] == "text/event-stream"
        assert response["Cache-Control"] == "no-cache"
        content = response.content.decode()
        events = content.strip().split("\n\n")
        assert len(events) == 3


@pytest.mark.asyncio
class TestAsyncHeaders:
    async def test_async_temporal_response_headers(self):
        response = await async_client.get("/jsonl/with-headers")
        assert response.status_code == 200
        assert response["X-Custom"] == "async-hello"
        assert "token" in response.cookies


# --- OpenAPI Schema ---


class TestOpenAPISchema:
    def test_jsonl_openapi(self):
        schema = api.get_openapi_schema()
        path = schema["paths"]["/api/jsonl/items"]["get"]
        resp = path["responses"][200]
        assert "application/jsonl" in resp["content"]
        item_schema = resp["content"]["application/jsonl"]["schema"]
        # Should reference the Item schema
        assert item_schema.get("$ref") or item_schema.get("properties")

    def test_sse_openapi(self):
        schema = api.get_openapi_schema()
        path = schema["paths"]["/api/sse/items"]["get"]
        resp = path["responses"][200]
        assert "text/event-stream" in resp["content"]
        sse_schema = resp["content"]["text/event-stream"]["schema"]
        assert sse_schema["type"] == "object"
        assert "data" in sse_schema["properties"]


# --- Custom StreamFormat ---


class NDJSON(StreamFormat):
    media_type = "application/x-ndjson"

    @classmethod
    def format_chunk(cls, data: str) -> str:
        return data + "\n"


custom_api = NinjaAPI()


@custom_api.get("/ndjson/items", response=NDJSON[Item])
def ndjson_items(request):
    for i in range(2):
        yield {"name": f"item-{i}", "price": float(i)}


custom_client = TestClient(custom_api)


class TestCustomFormat:
    def test_custom_ndjson(self):
        response = custom_client.get("/ndjson/items")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/x-ndjson"
        lines = response.content.decode().strip().split("\n")
        assert len(lines) == 2

    def test_custom_openapi(self):
        schema = custom_api.get_openapi_schema()
        path = schema["paths"]["/api/ndjson/items"]["get"]
        resp = path["responses"][200]
        assert "application/x-ndjson" in resp["content"]


# --- Multiple methods ---

multi_api = NinjaAPI()


@multi_api.patch("/patch-stream", response=JSONL[Item])
def patch_stream(request):
    yield {"name": "patched", "price": 0.0}


@multi_api.put("/put-stream", response=JSONL[Item])
def put_stream(request):
    yield {"name": "put", "price": 0.0}


@multi_api.delete("/delete-stream", response=JSONL[Item])
def delete_stream(request):
    yield {"name": "deleted", "price": 0.0}


multi_client = TestClient(multi_api)


class TestMultipleMethods:
    def test_patch_stream(self):
        response = multi_client.patch("/patch-stream")
        assert response.status_code == 200
        assert json.loads(response.content.decode().strip()) == {
            "name": "patched",
            "price": 0.0,
        }

    def test_put_stream(self):
        response = multi_client.put("/put-stream")
        assert response.status_code == 200
        assert json.loads(response.content.decode().strip()) == {
            "name": "put",
            "price": 0.0,
        }

    def test_delete_stream(self):
        response = multi_client.delete("/delete-stream")
        assert response.status_code == 200
        assert json.loads(response.content.decode().strip()) == {
            "name": "deleted",
            "price": 0.0,
        }


# --- Checked streams (cursor envelopes + terminal receipt) ---


class Stat(Schema):
    id: str
    count: int


checked_api = NinjaAPI()

stats_data: list = []
cleanup_log: list = []


@checked_api.get("/checked/stats", response=JSONL[Stat].checked())
def checked_stats(request, cursor: Optional[str] = None):
    resume = cursor is None
    for record in stats_data:
        if not resume:
            resume = record["id"] == cursor
            continue
        yield StreamItem(dict(record), cursor=record["id"])


@checked_api.get("/checked/cleanup", response=JSONL[Stat].checked())
def checked_cleanup(request):
    try:
        for i, ident in enumerate("ABC"):
            yield {"id": ident, "count": i}
    finally:
        cleanup_log.append("closed")


@checked_api.get("/checked/cleanup-error", response=JSONL[Stat].checked())
def checked_cleanup_error(request):
    try:
        yield {"id": "A", "count": 1}
        yield {"id": "B", "count": 2}
        yield {"id": "C", "count": "oops"}
    finally:
        cleanup_log.append("closed")


@checked_api.get("/checked/boom", response=JSONL[Stat].checked())
def checked_boom(request):
    yield StreamItem({"id": "A", "count": 1}, cursor="A")
    raise RuntimeError("material lost")


@checked_api.get("/checked/broken-source", response=JSONL[Stat].checked())
def checked_broken_source(request):
    raise RuntimeError("cannot open material")
    yield  # pragma: no cover


@checked_api.exception_handler(RuntimeError)
def checked_runtime_error(request, exc):
    return checked_api.create_response(request, {"detail": str(exc)}, status=500)


@checked_api.get("/checked/sse-stats", response=SSE[Stat].checked())
def checked_sse_stats(request):
    yield StreamItem({"id": "A", "count": 1}, cursor="A")
    yield StreamItem({"id": "B", "count": "oops"}, cursor="B")


checked_client = TestClient(checked_api)


@pytest.fixture
def stats():
    data = [
        {"id": "A", "count": 1},
        {"id": "B", "count": 2},
        {"id": "C", "count": 3},
    ]
    stats_data[:] = data
    async_stats_data[:] = data
    yield data
    stats_data[:] = []
    async_stats_data[:] = []


def _jsonl_lines(response):
    return [json.loads(line) for line in response.content.decode().strip().split("\n")]


class TestCheckedSync:
    def test_success_ends_with_ok_receipt(self, stats):
        response = checked_client.get("/checked/stats")
        assert response.status_code == 200
        entries = _jsonl_lines(response)
        assert len(entries) == 4
        assert entries[0] == {"data": {"id": "A", "count": 1}, "cursor": "A"}
        assert entries[1]["data"] == {"id": "B", "count": 2}
        assert entries[2]["data"] == {"id": "C", "count": 3}
        receipt = entries[3]
        # The end marker is not a normal item entry
        assert "data" not in receipt
        assert receipt == {"end": True, "status": "ok", "delivered": 3, "cursor": "C"}

    def test_midstream_error_receipt_keeps_cursor_at_last_good(self, stats):
        stats[2]["count"] = "oops"
        response = checked_client.get("/checked/stats")
        assert response.status_code == 200
        entries = _jsonl_lines(response)
        assert len(entries) == 3
        # Previously delivered items stay valid item envelopes
        assert entries[0]["data"]["id"] == "A"
        assert entries[1]["data"]["id"] == "B"
        receipt = entries[2]
        assert receipt["end"] is True
        assert receipt["status"] == "error"
        assert receipt["delivered"] == 2
        assert receipt["cursor"] == "B"  # resume position
        assert receipt["error"]["cursor"] == "C"  # failing item
        assert receipt["error"]["detail"][0]["loc"] == ["count"]

    def test_resume_after_fix_skips_delivered_items(self, stats):
        stats[2]["count"] = "oops"
        first = checked_client.get("/checked/stats")
        receipt = _jsonl_lines(first)[-1]
        assert receipt["cursor"] == "B"

        stats[2]["count"] = 3
        resumed = checked_client.get("/checked/stats?cursor=B")
        entries = _jsonl_lines(resumed)
        # A and B are not delivered again
        assert [entry["data"]["id"] for entry in entries[:-1]] == ["C"]
        assert entries[-1] == {
            "end": True,
            "status": "ok",
            "delivered": 1,
            "cursor": "C",
        }

    def test_retry_same_cursor_is_idempotent(self, stats):
        first = checked_client.get("/checked/stats?cursor=B")
        second = checked_client.get("/checked/stats?cursor=B")
        assert first.content == second.content
        entries = _jsonl_lines(first)
        assert [entry["data"]["id"] for entry in entries[:-1]] == ["C"]

    def test_first_item_error_is_normal_error_response(self, stats):
        stats[0]["count"] = "oops"
        response = checked_client.get("/checked/stats")
        assert response.status_code == 422
        assert response.streaming is False
        assert response["Content-Type"].startswith("application/json")
        detail = response.json()["detail"]
        assert detail[0]["loc"] == ["count"]

    def test_broken_source_is_normal_error_response(self):
        response = checked_client.get("/checked/broken-source")
        assert response.status_code == 500
        assert response.json() == {"detail": "cannot open material"}

    def test_midstream_source_error_becomes_error_receipt(self):
        response = checked_client.get("/checked/boom")
        assert response.status_code == 200
        entries = _jsonl_lines(response)
        assert entries[0]["data"]["id"] == "A"
        receipt = entries[-1]
        assert receipt["status"] == "error"
        assert receipt["delivered"] == 1
        assert receipt["cursor"] == "A"
        assert receipt["error"]["detail"][0]["type"] == "RuntimeError"

    def test_empty_stream_is_single_ok_receipt(self):
        stats_data[:] = []
        response = checked_client.get("/checked/stats")
        entries = _jsonl_lines(response)
        assert entries == [
            {"end": True, "status": "ok", "delivered": 0, "cursor": None}
        ]

    def test_sse_checked_uses_same_contract(self):
        response = checked_client.get("/checked/sse-stats")
        assert response.status_code == 200
        events = [
            json.loads(event[len("data: ") :])
            for event in response.content.decode().strip().split("\n\n")
        ]
        assert events[0] == {"data": {"id": "A", "count": 1}, "cursor": "A"}
        receipt = events[1]
        assert receipt["end"] is True
        assert receipt["status"] == "error"
        assert receipt["cursor"] == "A"
        assert receipt["error"]["cursor"] == "B"
        assert receipt["error"]["detail"][0]["loc"] == ["count"]


class TestCheckedCleanupSync:
    def test_full_consumption_closes_source_once(self):
        cleanup_log.clear()
        response = checked_client.get("/checked/cleanup")
        assert response.status_code == 200
        assert cleanup_log == ["closed"]

    def test_midstream_error_closes_source_once(self):
        cleanup_log.clear()
        response = checked_client.get("/checked/cleanup-error")
        entries = _jsonl_lines(response)
        assert entries[-1]["status"] == "error"
        assert cleanup_log == ["closed"]


# --- Async checked streams ---

async_checked_api = NinjaAPI()

async_stats_data: list = []
async_cleanup_log: list = []


@async_checked_api.get("/checked/stats", response=JSONL[Stat].checked())
async def async_checked_stats(request, cursor: Optional[str] = None):
    resume = cursor is None
    for record in async_stats_data:
        if not resume:
            resume = record["id"] == cursor
            continue
        yield StreamItem(dict(record), cursor=record["id"])


@async_checked_api.get("/checked/cleanup", response=JSONL[Stat].checked())
async def async_checked_cleanup(request):
    try:
        for i, ident in enumerate("ABC"):
            yield {"id": ident, "count": i}
    finally:
        async_cleanup_log.append("closed")


async_checked_client = TestAsyncClient(async_checked_api)


@pytest.mark.asyncio
class TestCheckedAsync:
    async def test_success_ends_with_ok_receipt(self, stats):
        response = await async_checked_client.get("/checked/stats")
        assert response.status_code == 200
        entries = _jsonl_lines(response)
        assert [entry["data"]["id"] for entry in entries[:-1]] == ["A", "B", "C"]
        assert entries[-1] == {
            "end": True,
            "status": "ok",
            "delivered": 3,
            "cursor": "C",
        }

    async def test_midstream_error_receipt_matches_sync_contract(self, stats):
        stats[2]["count"] = "oops"
        response = await async_checked_client.get("/checked/stats")
        entries = _jsonl_lines(response)
        assert [entry["data"]["id"] for entry in entries[:-1]] == ["A", "B"]
        receipt = entries[-1]
        assert receipt["end"] is True
        assert receipt["status"] == "error"
        assert receipt["delivered"] == 2
        assert receipt["cursor"] == "B"
        assert receipt["error"]["cursor"] == "C"
        assert receipt["error"]["detail"][0]["loc"] == ["count"]

    async def test_resume_after_fix_skips_delivered_items(self, stats):
        stats[2]["count"] = 3
        response = await async_checked_client.get("/checked/stats?cursor=B")
        entries = _jsonl_lines(response)
        assert [entry["data"]["id"] for entry in entries[:-1]] == ["C"]

    async def test_first_item_error_is_normal_error_response(self, stats):
        stats[0]["count"] = "oops"
        response = await async_checked_client.get("/checked/stats")
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["count"]

    async def test_full_consumption_closes_source_once(self):
        async_cleanup_log.clear()
        response = await async_checked_client.get("/checked/cleanup")
        assert response.status_code == 200
        assert async_cleanup_log == ["closed"]

    async def test_caller_cancel_closes_source_once(self):
        async_cleanup_log.clear()
        request = AsyncRequestFactory().get("/checked/cleanup")
        view = get_resolver(_CheckedUrlConf()).resolve(
            "/async-api/checked/cleanup"
        ).func
        response = await view(request)
        stream = response.streaming_content
        first = await stream.__aiter__().__anext__()
        assert json.loads(first)["data"]["id"] == "A"
        # Caller cancels: the server acloses the iterator and drops the response
        await stream.aclose()
        del stream, response
        gc.collect()
        for _ in range(50):
            if async_cleanup_log:
                break
            await asyncio.sleep(0.01)
        assert async_cleanup_log == ["closed"]


class _CheckedUrlConf:
    urlpatterns = [
        path("api/", checked_api.urls),
        path("async-api/", async_checked_api.urls),
    ]


class TestCheckedCallerCancelSync:
    pytestmark = pytest.mark.django_db

    def test_cancel_midstream_closes_source_once(self):
        cleanup_log.clear()
        with override_settings(ROOT_URLCONF=_CheckedUrlConf()):
            client = DjangoClient()
            response = client.get("/api/checked/cleanup")
            stream = iter(response.streaming_content)
            first = json.loads(next(stream))
            assert first["data"]["id"] == "A"
            response.close()
            assert cleanup_log == ["closed"]
            # A second close must not run cleanup again
            response.close()
        assert cleanup_log == ["closed"]

    def test_never_read_closes_source_once(self):
        cleanup_log.clear()
        with override_settings(ROOT_URLCONF=_CheckedUrlConf()):
            client = DjangoClient()
            response = client.get("/api/checked/cleanup")
            # Connection established, but no chunk is ever read
            response.close()
        assert cleanup_log == ["closed"]


class TestCheckedOpenAPI:
    def test_checked_jsonl_openapi(self):
        schema = checked_api.get_openapi_schema()
        resp = schema["paths"]["/api/checked/stats"]["get"]["responses"][200]
        chunk_schema = resp["content"]["application/jsonl"]["schema"]
        assert "oneOf" in chunk_schema
        envelope, receipt = chunk_schema["oneOf"]
        assert set(envelope["properties"]) == {"data", "cursor"}
        assert "end" in receipt["properties"]

    def test_checked_sse_openapi(self):
        schema = checked_api.get_openapi_schema()
        resp = schema["paths"]["/api/checked/sse-stats"]["get"]["responses"][200]
        sse_schema = resp["content"]["text/event-stream"]["schema"]
        assert "oneOf" in sse_schema["properties"]["data"]
