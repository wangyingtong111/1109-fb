#  Licensed to Elasticsearch B.V. under one or more contributor
#  license agreements. See the NOTICE file distributed with
#  this work for additional information regarding copyright
#  ownership. Elasticsearch B.V. licenses this file to you under
#  the Apache License, Version 2.0 (the "License"); you may
#  not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
# 	http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing,
#  software distributed under the License is distributed on an
#  "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
#  KIND, either express or implied.  See the License for the
#  specific language governing permissions and limitations
#  under the License.

"""Tests for chunk-boundary-safe streaming NDJSON consumption."""

import pytest

from elastic_transport import (
    ApiResponseMeta,
    HttpHeaders,
    NdjsonLineError,
    NdjsonLineReader,
    NdjsonSerializer,
    NdjsonStreamResponse,
    NodeConfig,
    SerializationError,
    Transport,
)
from elastic_transport._node import NodeApiResponse
from elastic_transport._node._base import BaseNode

# The decisive scenario from the task: the first chunk holds one complete
# record and stops in the middle of the Chinese character "字" (U+5B57,
# UTF-8 bytes E5 AD 97); the next chunk completes the second line and the
# body ends on the still-open third record.
FIRST_RECORD = b'{"v":1}\n'
SECOND_AND_THIRD = '{"v":"字"}\n{"v":'.encode("utf-8")
SCENARIO_CHUNKS = [
    FIRST_RECORD + SECOND_AND_THIRD[:8],
    SECOND_AND_THIRD[8:],
]
SCENARIO_BODY = b"".join(SCENARIO_CHUNKS)


class _DummyNdjsonNode(BaseNode):
    def __init__(self, config: NodeConfig):
        super().__init__(config)
        self.body = config._extras.pop("body", b"")
        self.status = config._extras.pop("status", 200)
        self.response_headers = config._extras.pop(
            "headers", {"content-type": "application/x-ndjson"}
        )
        self.calls = []

    def perform_request(
        self, method, target, body=None, headers=None, request_timeout=None
    ):
        self.calls.append((method, target))
        meta = ApiResponseMeta(
            status=self.status,
            http_version="1.1",
            headers=HttpHeaders(self.response_headers),
            duration=0.0,
            node=self.config,
        )
        return NodeApiResponse(meta, self.body)

    def close(self):
        pass


def _transport(body=b"", **kwargs):
    config = NodeConfig(
        "http", "localhost", 9200, _extras={"body": body, **kwargs.pop("extras", {})}
    )
    transport = Transport(
        [config],
        node_class=_DummyNdjsonNode,
        randomize_nodes_in_pool=False,
        meta_header=False,
        max_retries=0,
        **kwargs,
    )
    return transport, transport.node_pool.get()


def _collect_with_diagnostic(iterator):
    seen = []
    try:
        for record in iterator:
            seen.append(record)
    except SerializationError as error:
        seen.append(f"truncated:{error.line_number}")
    return seen


def test_decisive_scenario_stateful_reader():
    reader = NdjsonLineReader()
    seen = []
    try:
        seen.extend(reader.feed(SCENARIO_CHUNKS[0]))
        seen.extend(reader.feed(SCENARIO_CHUNKS[1]))
        seen.extend(reader.finish())
    except NdjsonLineError as error:
        assert error.line_number == 3
        assert error.truncated is True
        assert error.line == b'{"v":'
        seen.append(f"truncated:{error.line_number}")

    assert seen == [{"v": 1}, {"v": "字"}, "truncated:3"]
    assert reader.delivered == 2
    assert reader.line_number == 3


def test_decisive_scenario_iterator_delivers_each_line_once():
    serializer = NdjsonSerializer()
    lines = serializer.iter_lines(iter(SCENARIO_CHUNKS))

    assert next(lines) == {"v": 1}
    assert next(lines) == {"v": "字"}

    with pytest.raises(NdjsonLineError) as exc_info:
        next(lines)
    assert exc_info.value.line_number == 3
    assert exc_info.value.truncated is True


def test_collect_helper_matches_acceptance_observation():
    stream = NdjsonSerializer().iter_lines(iter(SCENARIO_CHUNKS))
    assert _collect_with_diagnostic(stream) == [
        {"v": 1},
        {"v": "字"},
        "truncated:3",
    ]


@pytest.mark.parametrize("split_at", range(1, len(SCENARIO_BODY)))
def test_every_chunk_boundary_reconstructs_lines(split_at):
    chunks = [SCENARIO_BODY[:split_at], SCENARIO_BODY[split_at:]]
    reader = NdjsonLineReader()
    seen = []
    try:
        for chunk in chunks:
            seen.extend(reader.feed(chunk))
        seen.extend(reader.finish())
    except NdjsonLineError as error:
        seen.append(f"truncated:{error.line_number}")
    assert seen == [{"v": 1}, {"v": "字"}, "truncated:3"]


def test_one_byte_chunks():
    reader = NdjsonLineReader()
    seen = []
    try:
        for index in range(0, len(SCENARIO_BODY), 1):
            seen.extend(reader.feed(SCENARIO_BODY[index : index + 1]))
        seen.extend(reader.finish())
    except NdjsonLineError as error:
        seen.append(f"truncated:{error.line_number}")
    assert seen == [{"v": 1}, {"v": "字"}, "truncated:3"]


def test_loads_keeps_complete_bytes_behavior():
    serializer = NdjsonSerializer()
    assert serializer.loads(FIRST_RECORD + b'{"v":2}\n') == [
        {"v": 1},
        {"v": 2},
    ]
    with pytest.raises(SerializationError):
        serializer.loads(SCENARIO_BODY)


def test_empty_lines_are_ignored_and_counted_for_diagnostics():
    reader = NdjsonLineReader()
    body = b'{"a":1}\n\n{"b":2}\n{"c":'
    records = reader.feed(body[:12]) + reader.feed(body[12:])
    with pytest.raises(NdjsonLineError) as exc_info:
        reader.finish()
    assert records == [{"a": 1}, {"b": 2}]
    # Lines: 1={"a":1}, 2=empty, 3={"b":2}, 4=truncated {"c":
    assert exc_info.value.line_number == 4


def test_crlf_line_endings_across_chunks():
    reader = NdjsonLineReader()
    # The CR of the first CRLF pair arrives alone in the first chunk.
    first = b'{"a":1}\r'
    second = b'\n{"b":"\xe5\xad\x97"}\r\n{"c":'
    assert reader.feed(first) == []
    records = reader.feed(second)
    with pytest.raises(NdjsonLineError) as exc_info:
        reader.finish()
    assert records == [{"a": 1}, {"b": "字"}]
    assert exc_info.value.line_number == 3


def test_final_valid_line_without_trailing_newline():
    reader = NdjsonLineReader()
    assert reader.feed(b'{"a":1}\n{"b":2}') == [{"a": 1}]
    assert reader.finish() == [{"b": 2}]
    assert reader.delivered == 2
    assert reader.finish() == []


def test_invalid_terminated_line_reports_its_line_number():
    reader = NdjsonLineReader()
    with pytest.raises(NdjsonLineError) as exc_info:
        reader.feed(b'{"ok":1}\n{"bad":}\n')
    assert exc_info.value.line_number == 2
    assert exc_info.value.truncated is False

    # The first valid line was already delivered before the bad line.
    assert reader.delivered == 1


def test_feed_rejects_non_bytes_and_finish_is_terminal():
    reader = NdjsonLineReader()
    with pytest.raises(TypeError):
        reader.feed('{"v":1}\n')
    reader.finish()
    with pytest.raises(RuntimeError):
        reader.feed(b"{}")


def test_stream_response_carries_meta_and_releases_source():
    meta = ApiResponseMeta(
        status=200,
        http_version="1.1",
        headers=HttpHeaders(
            {"content-type": "application/x-ndjson", "x-request-id": "abc"}
        ),
        duration=0.01,
        node=NodeConfig("http", "localhost", 9200),
    )
    released = []
    stream = NdjsonStreamResponse(
        meta,
        NdjsonSerializer().iter_lines(iter(SCENARIO_CHUNKS)),
        on_close=lambda: released.append(True),
    )

    assert stream.meta is meta
    assert stream.meta.status == 200
    assert stream.meta.headers["content-type"] == "application/x-ndjson"
    assert stream.meta.headers["x-request-id"] == "abc"
    assert stream.meta.mimetype == "application/x-ndjson"
    assert next(stream) == {"v": 1}
    assert next(stream) == {"v": "字"}

    stream.close()
    stream.close()  # idempotent
    assert released == [True]
    with pytest.raises(StopIteration):
        next(stream)


def test_stream_response_context_manager_closes_early():
    released = []
    stream = NdjsonStreamResponse(
        ApiResponseMeta(
            200, "1.1", HttpHeaders(), 0.0, NodeConfig("http", "localhost", 9200)
        ),
        NdjsonSerializer().iter_lines(iter(SCENARIO_CHUNKS)),
        on_close=lambda: released.append(True),
    )
    with stream as opened:
        assert opened is stream
        assert next(opened) == {"v": 1}
        assert next(opened) == {"v": "字"}
    assert released == [True]


def test_transport_stream_opt_in_end_to_end():
    transport, node = _transport(body=SCENARIO_BODY)
    response = transport.perform_request("POST", "/batch", stream=True)

    assert isinstance(response, NdjsonStreamResponse)
    assert response.meta.status == 200
    assert response.meta.mimetype == "application/x-ndjson"
    assert _collect_with_diagnostic(response) == [
        {"v": 1},
        {"v": "字"},
        "truncated:3",
    ]
    assert len(node.calls) == 1
    transport.close()


def test_transport_default_full_response_unchanged():
    body = FIRST_RECORD + b'{"v":2}\n'
    transport, node = _transport(body=body)
    response = transport.perform_request("POST", "/batch")

    assert response.meta.status == 200
    assert response.body == [{"v": 1}, {"v": 2}]
    assert len(node.calls) == 1
    transport.close()


def test_transport_stream_early_close_does_not_replay():
    body = FIRST_RECORD + b'{"v":"\xe5\xad\x97"}\n{"v":3}\n{"v":4}\n'
    transport, node = _transport(body=body)

    with transport.perform_request("GET", "/batch", stream=True) as stream:
        assert next(stream) == {"v": 1}
        assert next(stream) == {"v": "字"}

    assert len(node.calls) == 1

    # A later request on the same transport/node is served normally and the
    # early release did not cause the first request to be sent again.
    following = transport.perform_request("GET", "/other")
    assert following.meta.status == 200
    assert following.body == [
        {"v": 1},
        {"v": "字"},
        {"v": 3},
        {"v": 4},
    ]
    assert len(node.calls) == 2
    transport.close()


def test_transport_stream_requires_ndjson_serializer():
    transport, _ = _transport(
        body=b'{"hello":"world"}',
        extras={"headers": {"content-type": "application/json"}},
    )
    with pytest.raises(SerializationError):
        transport.perform_request("GET", "/json", stream=True)
    transport.close()


def test_transport_stream_must_be_bool():
    transport, _ = _transport()
    with pytest.raises(TypeError):
        transport.perform_request("GET", "/", stream="yes")  # type: ignore[arg-type]
    transport.close()


def test_new_public_names_exported():
    import elastic_transport

    for name in (
        "NdjsonSerializer",
        "NdjsonLineReader",
        "NdjsonLineError",
        "NdjsonStreamResponse",
    ):
        assert hasattr(elastic_transport, name)
        assert name in elastic_transport.__all__
