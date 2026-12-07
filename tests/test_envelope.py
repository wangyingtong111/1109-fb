import pytest

import sentry_sdk.client
from sentry_sdk import capture_event
from sentry_sdk.envelope import (
    Envelope,
    Item,
    PayloadRef,
    TruncatedItemError,
)
from sentry_sdk.session import Session
from sentry_sdk.utils import json_dumps


def generate_event_item():
    return {
        "event_id": "15210411201320122115110420122013",
        "message": "hello",
        "contexts": {
            "trace": {
                "trace_id": "12312012123120121231201212312012",
                "span_id": "0415201309082013",
                "dynamic_sampling_context": {
                    "trace_id": "12312012123120121231201212312012",
                    "sample_rate": "1.0",
                    "environment": "dogpark",
                    "release": "off.leash.park",
                    "public_key": "dogsarebadatkeepingsecrets",
                    "transaction": "/interactions/other-dogs/new-dog",
                },
            }
        },
    }


def test_add_and_get_basic_event():
    envelope = Envelope()

    expected = {"message": "Hello, World!"}
    envelope.add_event(expected)

    assert envelope.get_event() == {"message": "Hello, World!"}


def test_add_and_get_session():
    envelope = Envelope()

    expected = Session()
    envelope.add_session(expected)

    (item,) = [item for item in envelope if item.type == "session"]
    assert item.payload.json == expected.to_json()


def test_envelope_headers(sentry_init, capture_envelopes, monkeypatch):
    monkeypatch.setattr(
        sentry_sdk.client,
        "format_timestamp",
        lambda x: "2012-11-21T12:31:12.415908Z",
    )

    sentry_init(
        dsn="https://dogsarebadatkeepingsecrets@squirrelchasers.ingest.sentry.io/12312012",
    )
    envelopes = capture_envelopes()

    capture_event(generate_event_item())

    assert len(envelopes) == 1

    assert envelopes[0].headers == {
        "event_id": "15210411201320122115110420122013",
        "sent_at": "2012-11-21T12:31:12.415908Z",
        "trace": {
            "trace_id": "12312012123120121231201212312012",
            "sample_rate": "1.0",
            "environment": "dogpark",
            "release": "off.leash.park",
            "public_key": "dogsarebadatkeepingsecrets",
            "transaction": "/interactions/other-dogs/new-dog",
        },
    }


def test_envelope_with_sized_items():
    """
    Tests that it successfully parses envelopes with
    the item size specified in the header
    """
    envelope_raw = (
        b'{"event_id":"9ec79c33ec9942ab8353589fcb2e04dc"}\n'
        b'{"type":"type1","length":4 }\n1234\n'
        b'{"type":"type2","length":4 }\nabcd\n'
        b'{"type":"type3","length":0}\n\n'
        b'{"type":"type4","length":4 }\nab12\n'
    )
    envelope_raw_eof_terminated = envelope_raw[:-1]

    for envelope in (envelope_raw, envelope_raw_eof_terminated):
        actual = Envelope.deserialize(envelope)

        items = [item for item in actual]

        assert len(items) == 4

        assert items[0].type == "type1"
        assert items[0].get_bytes() == b"1234"

        assert items[1].type == "type2"
        assert items[1].get_bytes() == b"abcd"

        assert items[2].type == "type3"
        assert items[2].get_bytes() == b""

        assert items[3].type == "type4"
        assert items[3].get_bytes() == b"ab12"

        assert actual.headers["event_id"] == "9ec79c33ec9942ab8353589fcb2e04dc"


def test_envelope_with_implicitly_sized_items():
    """
    Tests that it successfully parses envelopes with
    the item size not specified in the header
    """
    envelope_raw = (
        b'{"event_id":"9ec79c33ec9942ab8353589fcb2e04dc"}\n'
        b'{"type":"type1"}\n1234\n'
        b'{"type":"type2"}\nabcd\n'
        b'{"type":"type3"}\n\n'
        b'{"type":"type4"}\nab12\n'
    )
    envelope_raw_eof_terminated = envelope_raw[:-1]

    for envelope in (envelope_raw, envelope_raw_eof_terminated):
        actual = Envelope.deserialize(envelope)
        assert actual.headers["event_id"] == "9ec79c33ec9942ab8353589fcb2e04dc"

        items = [item for item in actual]

        assert len(items) == 4

        assert items[0].type == "type1"
        assert items[0].get_bytes() == b"1234"

        assert items[1].type == "type2"
        assert items[1].get_bytes() == b"abcd"

        assert items[2].type == "type3"
        assert items[2].get_bytes() == b""

        assert items[3].type == "type4"
        assert items[3].get_bytes() == b"ab12"


def test_envelope_with_two_attachments():
    """
    Test that items are correctly parsed in an envelope with to size specified items
    """
    two_attachments = (
        b'{"event_id":"9ec79c33ec9942ab8353589fcb2e04dc","dsn":"https://e12d836b15bb49d7bbf99e64295d995b:@sentry.io/42"}\n'
        + b'{"type":"attachment","length":10,"content_type":"text/plain","filename":"hello.txt"}\n'
        + b"\xef\xbb\xbfHello\r\n\n"
        + b'{"type":"event","length":41,"content_type":"application/json","filename":"application.log"}\n'
        + b'{"message":"hello world","level":"error"}\n'
    )
    two_attachments_eof_terminated = two_attachments[
        :-1
    ]  # last \n is optional, without it should still be a valid envelope

    for envelope_raw in (two_attachments, two_attachments_eof_terminated):
        actual = Envelope.deserialize(envelope_raw)
        items = [item for item in actual]

        assert len(items) == 2
        assert items[0].get_bytes() == b"\xef\xbb\xbfHello\r\n"
        assert items[1].payload.json == {"message": "hello world", "level": "error"}


def test_envelope_with_empty_attachments():
    """
    Test that items are correctly parsed in an envelope with two 0 length items (with size specified in the header
    """
    two_empty_attachments = (
        b'{"event_id":"9ec79c33ec9942ab8353589fcb2e04dc"}\n'
        + b'{"type":"attachment","length":0}\n\n'
        + b'{"type":"attachment","length":0}\n\n'
    )

    two_empty_attachments_eof_terminated = two_empty_attachments[
        :-1
    ]  # last \n is optional, without it should still be a valid envelope

    for envelope_raw in (two_empty_attachments, two_empty_attachments_eof_terminated):
        actual = Envelope.deserialize(envelope_raw)
        items = [item for item in actual]

        assert len(items) == 2
        assert items[0].get_bytes() == b""
        assert items[1].get_bytes() == b""


def test_envelope_without_headers():
    """
    Test that an envelope without headers is parsed successfully
    """
    envelope_without_headers = (
        b"{}\n" + b'{"type":"session"}\n' + b'{"started": "2020-02-07T14:16:00Z"}'
    )
    actual = Envelope.deserialize(envelope_without_headers)
    items = [item for item in actual]

    assert len(items) == 1
    assert items[0].payload.get_bytes() == b'{"started": "2020-02-07T14:16:00Z"}'


def test_envelope_item_data_category_mapping():
    """Test that envelope items map to correct data categories for rate limiting."""
    test_cases = [
        ("event", "error"),
        ("log", "log_item"),
        ("session", "session"),
        ("attachment", "attachment"),
        ("client_report", "internal"),
        ("profile_chunk", "profile_chunk"),
        ("check_in", "monitor"),
        ("unknown_type", "default"),
    ]

    for item_type, expected_category in test_cases:
        item = Item(payload=PayloadRef(json={"test": "data"}), type=item_type)
        assert item.data_category == expected_category


def generate_indexed_envelope():
    extension_payload = (
        b"\x00\x01binary\nwith\nnewlines\n"
        b'{"type":"attachment","length":4}\nfake'  # not a real item header
    )
    event = {"message": "hello world", "level": "error"}
    event_payload = json_dumps(event)
    attachment_payload = b"\xef\xbb\xbfHello\r\n"

    envelope_raw = (
        b'{"event_id":"9ec79c33ec9942ab8353589fcb2e04dc"}\n'
        + json_dumps(
            {
                "type": "unknown_extension",
                "length": len(extension_payload),
                "content_type": "application/octet-stream",
                "filename": "ext.bin",
            }
        )
        + b"\n"
        + extension_payload
        + b"\n"
        + json_dumps(
            {
                "type": "event",
                "length": len(event_payload),
                "content_type": "application/json",
            }
        )
        + b"\n"
        + event_payload
        + b"\n"
        + json_dumps(
            {
                "type": "attachment",
                "length": len(attachment_payload),
                "content_type": "text/plain",
                "filename": "hello.txt",
            }
        )
        + b"\n"
        + attachment_payload
        + b"\n"
    )
    return envelope_raw, extension_payload, event, attachment_payload


def test_envelope_index_summary_and_forwarding():
    envelope_raw, extension_payload, event, attachment_payload = (
        generate_indexed_envelope()
    )

    index = Envelope.index(envelope_raw)

    assert index.headers == {"event_id": "9ec79c33ec9942ab8353589fcb2e04dc"}

    # the unknown binary payload (which contains newlines and even a
    # header-looking line) is not mistaken for item headers
    assert len(index) == 3
    assert [item.type for item in index] == [
        "unknown_extension",
        "event",
        "attachment",
    ]
    assert [item.filename for item in index] == ["ext.bin", None, "hello.txt"]
    assert [item.length for item in index] == [
        len(extension_payload),
        len(json_dumps(event)),
        len(attachment_payload),
    ]
    for item, payload in zip(
        index, [extension_payload, json_dumps(event), attachment_payload]
    ):
        assert envelope_raw[item.offset : item.offset + item.length] == payload

    # only the event payload is opened; the other items stay unread
    envelope = index.to_envelope(open_items={1})

    assert envelope.get_event() == event
    assert envelope.items[0].payload.bytes is None
    assert envelope.items[2].payload.bytes is None

    # forwarding preserves item order, lengths and raw payloads
    assert [item.type for item in envelope.items] == [
        "unknown_extension",
        "event",
        "attachment",
    ]
    assert envelope.items[0].get_bytes() == extension_payload
    assert envelope.items[2].get_bytes() == attachment_payload
    assert envelope.serialize() == Envelope.deserialize(envelope_raw).serialize()


def test_envelope_index_open_item():
    envelope_raw, extension_payload, event, _ = generate_indexed_envelope()

    index = Envelope.index(envelope_raw)

    event_item = index.open_item(1)
    assert event_item.payload.json == event

    extension_item = index.open_item(0)
    assert extension_item.get_bytes() == extension_payload


def test_envelope_index_implicitly_sized_item():
    envelope_raw = (
        b'{"event_id":"9ec79c33ec9942ab8353589fcb2e04dc"}\n'
        b'{"type":"session"}\n'
        b'{"started": "2020-02-07T14:16:00Z"}'
    )

    index = Envelope.index(envelope_raw)

    assert len(index) == 1
    assert index.items[0].type == "session"
    assert index.items[0].length == len(b'{"started": "2020-02-07T14:16:00Z"}')
    assert (
        index.open_item(0).get_bytes() == b'{"started": "2020-02-07T14:16:00Z"}'
    )


def test_envelope_index_truncated_item():
    envelope_raw, _, _, _ = generate_indexed_envelope()

    index = Envelope.index(envelope_raw)
    # cut the stream inside the attachment payload (the last item)
    truncated = envelope_raw[: index.items[2].offset + 2]

    with pytest.raises(TruncatedItemError) as excinfo:
        Envelope.index(truncated)

    error = excinfo.value
    assert error.index == 2
    assert error.headers["type"] == "attachment"
    assert error.expected_length == index.items[2].length
    assert error.received_length == 2
