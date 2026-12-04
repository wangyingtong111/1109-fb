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

import asyncio
from types import SimpleNamespace as NS
from typing import Any, List, Optional

import pytest

from elastic_transport import (
    ApiResponseMeta,
    AsyncTransport,
    BaseAsyncNode,
    BaseNode,
    ConnectionError,
    HttpHeaders,
    NodeConfig,
    RequestBody,
    RetryPolicy,
    SendPhase,
    SendReceipt,
    Transport,
)
from elastic_transport._body import attach_send_receipt


def node_config(host: str = "localhost", port: int = 9200) -> NodeConfig:
    return NodeConfig("http", host, port)


def ok_response() -> NS:
    return NS(
        meta=ApiResponseMeta(
            200,
            "1.1",
            HttpHeaders({"content-type": "application/json"}),
            0.0,
            node_config(),
        ),
        body=b'{"ok":true}',
    )


class ScriptedNode(BaseNode):
    def __init__(self, config: NodeConfig, script: Any):
        super().__init__(config)
        self._script = script
        self.calls: List[Any] = []

    def perform_request(
        self,
        method: str,
        target: str,
        body: Optional[Any] = None,
        headers: Optional[HttpHeaders] = None,
        request_timeout: Any = None,
    ):
        self.calls.append(body)
        try:
            return self._script(self, body)
        except Exception as exc:
            attach_send_receipt(exc, body)
            raise

    def close(self) -> None:
        pass


class AsyncScriptedNode(BaseAsyncNode):
    def __init__(self, config: NodeConfig, script: Any):
        super().__init__(config)
        self._script = script
        self.calls: List[Any] = []

    async def perform_request(
        self,
        method: str,
        target: str,
        body: Optional[Any] = None,
        headers: Optional[HttpHeaders] = None,
        request_timeout: Any = None,
    ):
        self.calls.append(body)
        try:
            return self._script(self, body)
        except Exception as exc:
            attach_send_receipt(exc, body)
            raise

    async def close(self) -> None:
        pass


def build_transport(script: Any, *, async_node: bool = False, **kwargs: Any):
    holder: dict = {}
    base = AsyncScriptedNode if async_node else ScriptedNode

    class _Node(base):  # type: ignore[misc, valid-type]
        def __init__(self, config: NodeConfig) -> None:
            super().__init__(config, script)
            holder["node"] = self

    transport_cls = AsyncTransport if async_node else Transport
    transport = transport_cls(
        [node_config()],
        node_class=_Node,
        randomize_nodes_in_pool=False,
        **kwargs,
    )
    return transport, holder


class CountingRecords:
    def __init__(self, records: List[dict]):
        self.records = records
        self.iterations = 0
        self.yields = 0

    def __iter__(self):
        self.iterations += 1
        for record in self.records:
            self.yields += 1
            yield record


def drain(body: Any) -> None:
    if body is None or isinstance(body, (bytes, bytearray, memoryview)):
        return
    for _block in body:
        pass


class ProbeNode(BaseNode):
    """Mirrors the standalone critical-et-04 probe's fake node."""

    def perform_request(self, *args: Any, **kwargs: Any):
        return PROBE_EVENTS(self, args, kwargs)

    def close(self) -> None:
        pass


PROBE_EVENTS: Any = None


def _probe_flow(part: bool):
    global PROBE_EVENTS
    calls: List[int] = []

    def events(node: BaseNode, args: tuple, kwargs: dict):
        calls.append(len(kwargs["body"]))
        if len(calls) == 1:
            error = ConnectionError("ended")
            error.accepted = 3 if part else 0  # type: ignore[attr-defined]
            raise error
        return ok_response()

    PROBE_EVENTS = events
    transport = Transport(
        [node_config("seed")],
        node_class=ProbeNode,
        randomize_nodes_in_pool=False,
        max_retries=1,
    )
    try:
        transport.perform_request(
            "POST",
            "/sample",
            body=[{"k": 3}],
            headers={"content-type": "application/x-ndjson"},
        )
    except ConnectionError as error:
        return calls, error
    return calls, None


def test_et04_probe_contract_default_policy():
    main_calls, main_error = _probe_flow(False)
    edge_calls, edge_error = _probe_flow(True)

    assert main_calls == [8, 8]
    assert main_error is None
    assert edge_calls == [8]
    assert isinstance(edge_error, ConnectionError)
    assert edge_error.message == "ended"
    receipt = edge_error.send_receipt
    assert receipt is not None
    assert receipt.accepted == 3
    assert receipt.delivered_range == (0, 3)
    assert receipt.started is True


def test_not_started_policy_retries_confirmed_not_started():
    records = CountingRecords([{"k": 1}, {"k": 2}, {"k": 3}])
    body = RequestBody.records(records, mimetype="application/x-ndjson")

    def script(node: ScriptedNode, sent_body: Any):
        if len(node.calls) == 1:
            error = ConnectionError("before any byte")
            error.accepted = 0  # type: ignore[attr-defined]
            raise error
        drain(sent_body)
        return ok_response()

    transport, holder = build_transport(
        script, max_retries=1, retry_policy=RetryPolicy.NOT_STARTED
    )
    response = transport.perform_request(
        "POST", "/bulk", body=body, headers={"content-type": "application/x-ndjson"}
    )
    assert response.meta.status == 200
    assert len(holder["node"].calls) == 2
    # The failed attempt never pulled a block, so the source is read once, by
    # the successful retry.
    assert records.iterations == 1
    assert records.yields == 3
    assert body.last_receipt is not None
    assert body.last_receipt.phase is SendPhase.COMPLETE


def test_not_started_policy_partial_delivery_is_terminal():
    records = CountingRecords([{"k": 1}, {"k": 2}, {"k": 3}])
    body = RequestBody.records(records, mimetype="application/x-ndjson")
    cause = OSError("connection reset by peer")
    first_block_length = len(b'{"k":1}\n')

    def script(node: ScriptedNode, sent_body: Any):
        if len(node.calls) == 1:
            first_block = next(sent_body)
            assert len(first_block) == first_block_length
            error = ConnectionError(
                "Connection error caused by: OSError", errors=(cause,)
            )
            raise error from cause
        return ok_response()

    transport, holder = build_transport(
        script, max_retries=2, retry_policy=RetryPolicy.NOT_STARTED
    )
    with pytest.raises(ConnectionError) as exc_info:
        transport.perform_request(
            "POST", "/bulk", body=body, headers={"content-type": "application/x-ndjson"}
        )

    assert len(holder["node"].calls) == 1
    error = exc_info.value
    assert error.__cause__ is cause
    assert error.errors and error.errors[0] is cause
    receipt = error.send_receipt
    assert receipt is not None
    assert receipt.chunks == 1
    assert receipt.accepted == first_block_length
    assert receipt.delivered_range == (0, first_block_length)
    assert receipt.started is True
    assert records.iterations == 1
    assert records.yields == 1


def test_not_started_policy_unknown_progress_is_conservative():
    def script(node: ScriptedNode, sent_body: Any):
        if len(node.calls) == 1:
            # Text claims nothing was sent, but there is no structured signal.
            raise ConnectionError("failed before sending any bytes (accepted=0?)")
        return ok_response()

    transport, holder = build_transport(
        script, max_retries=2, retry_policy="not_started"
    )
    with pytest.raises(ConnectionError) as exc_info:
        transport.perform_request(
            "POST",
            "/json",
            body={"batch": True},
            headers={"content-type": "application/json"},
        )

    assert len(holder["node"].calls) == 1
    receipt = exc_info.value.send_receipt
    assert receipt is not None
    assert receipt.phase is SendPhase.UNKNOWN
    assert receipt.started is None


def test_connection_policy_retries_replayable_partial_body():
    records = CountingRecords([{"k": 1}, {"k": 2}])
    body = RequestBody.records(records, mimetype="application/x-ndjson")

    def script(node: ScriptedNode, sent_body: Any):
        drain(sent_body)
        if len(node.calls) == 1:
            raise ConnectionError("ended after body")
        return ok_response()

    transport, holder = build_transport(
        script, max_retries=1, retry_policy=RetryPolicy.CONNECTION
    )
    response = transport.perform_request(
        "POST", "/bulk", body=body, headers={"content-type": "application/x-ndjson"}
    )
    assert response.meta.status == 200
    assert len(holder["node"].calls) == 2
    assert records.iterations == 2
    assert records.yields == 4


def test_auto_policy_keeps_legacy_retry_without_progress_signal():
    def script(node: ScriptedNode, sent_body: Any):
        if len(node.calls) <= 2:
            raise ConnectionError("abandon ship")
        return ok_response()

    transport, holder = build_transport(script, max_retries=2)
    response = transport.perform_request("GET", "/")
    assert response.meta.status == 200
    assert len(holder["node"].calls) == 3


def test_tee_collects_blocks_without_rereading_source():
    reads = {"count": 0}

    def counting_source():
        for block in (b'{"k":1}\n', b'{"k":2}\n', b'{"k":3}\n'):
            reads["count"] += 1
            yield block

    source = counting_source()
    body = RequestBody.chunks(source, collect_blocks=True)
    receipt = SendReceipt()
    view = body.open(receipt)
    blocks = list(view)

    assert blocks == [b'{"k":1}\n', b'{"k":2}\n', b'{"k":3}\n']
    assert reads["count"] == 3
    assert receipt.blocks == blocks
    assert receipt.accepted == sum(len(block) for block in blocks)
    assert receipt.chunks == 3
    assert receipt.phase is SendPhase.COMPLETE

    # A second open of the exhausted one-pass source yields nothing and does
    # not cause extra reads used for recording.
    second_receipt = SendReceipt()
    assert list(body.open(second_receipt)) == []
    assert reads["count"] == 3


def test_legacy_bytes_and_object_bodies_unchanged():
    seen = {}

    class CompatNode(BaseNode):
        def perform_request(self, method, target, body=None, headers=None, request_timeout=None):
            seen["body"] = body
            return ok_response()

    transport = Transport(
        [node_config()], node_class=CompatNode, randomize_nodes_in_pool=False
    )
    transport.perform_request(
        "POST", "/json", body={"a": 1},
        headers={"content-type": "application/json"},
    )
    assert seen["body"] == b'{"a":1}'
    assert isinstance(seen["body"], bytes)

    transport.perform_request(
        "POST", "/text", body=b"raw", headers={"content-type": "text/plain"}
    )
    assert seen["body"] == b"raw"


def test_invalid_retry_policy_raises():
    with pytest.raises(ValueError):
        Transport([node_config()], retry_policy="never")


def test_async_policy_parity():
    async def run() -> None:
        def edge_script(node: AsyncScriptedNode, sent_body: Any):
            if len(node.calls) == 1:
                error = ConnectionError("ended")
                error.accepted = 3  # type: ignore[attr-defined]
                raise error
            return ok_response()

        transport, holder = build_transport(
            edge_script, async_node=True, retry_policy=RetryPolicy.NOT_STARTED
        )
        with pytest.raises(ConnectionError) as exc_info:
            await transport.perform_request(
                "POST",
                "/sample",
                body=[{"k": 3}],
                headers={"content-type": "application/x-ndjson"},
            )
        assert len(holder["node"].calls) == 1
        assert exc_info.value.send_receipt is not None
        assert exc_info.value.send_receipt.accepted == 3
        await transport.close()

        def main_script(node: AsyncScriptedNode, sent_body: Any):
            if len(node.calls) == 1:
                error = ConnectionError("ended")
                error.accepted = 0  # type: ignore[attr-defined]
                raise error
            return ok_response()

        transport2, holder2 = build_transport(main_script, async_node=True)
        response = await transport2.perform_request(
            "POST",
            "/sample",
            body=[{"k": 3}],
            headers={"content-type": "application/x-ndjson"},
        )
        assert response.meta.status == 200
        assert len(holder2["node"].calls) == 2
        await transport2.close()

    asyncio.run(run())


def test_policy_string_alias_and_transport_default():
    transport = Transport([node_config()], retry_policy="not_started")
    assert transport.retry_policy is RetryPolicy.NOT_STARTED
    transport.close()
