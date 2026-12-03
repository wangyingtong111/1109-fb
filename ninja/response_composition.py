"""Composition helpers for temporal response metadata.

Django Ninja builds a temporal response before a view runs.  Structured
results are rendered onto that response, while a view that returns an
``HttpResponse`` would normally bypass it completely.  The helpers in this
module let the framework carry the controlled metadata (receipt-style
headers and cookies) over to that native response without taking ownership
of the native response's representation.

The native response always wins.  In particular, its content type, download
name, body/content headers, cookies and explicitly deleted headers are never
overwritten or resurrected.
"""

from contextvars import ContextVar, Token
from typing import Iterable, Optional

from django.http.response import HttpResponseBase, ResponseHeaders

__all__ = [
    "begin_header_deletion_tracking",
    "compose_response_metadata",
    "end_header_deletion_tracking",
    "is_receipt_header",
]


# Headers that control message framing or the media type must stay with the
# native response; filling them from the temporal response could turn an
# empty/no-body response into a rendered representation.
_REPRESENTATION_HEADERS = frozenset(
    {
        "content-encoding",
        "content-length",
        "content-range",
        "content-type",
        "trailer",
        "transfer-encoding",
    }
)

# A preview/staged representation is a property of the actual body branch,
# not a portable receipt.  Its presence is meaningful only when the native
# response selected that branch (the probe sets ``Staged`` there).
_PREVIEW_STATE_HEADERS = frozenset(
    {"preview", "staged", "x-preview", "x-preview-state", "x-staged"}
)

# These field values are allowed to repeat independently; they can be
# combined into a single Django header value.  Singleton fields keep only
# their first temporal value.
_REPEATABLE_HEADERS = frozenset(
    {"link", "proxy-authenticate", "vary", "warning", "www-authenticate"}
)


# All other temporal metadata is treated as controlled receipt metadata,
# unless the native response already supplied its own value.  Applications
# can additionally mark a name explicitly with
# ``TemporalResponse.set_receipt_header()``.
def is_receipt_header(name: str) -> bool:
    """Return whether a temporal header is controlled receipt metadata."""
    lower = name.lower()
    return (
        lower not in _REPRESENTATION_HEADERS
        and lower not in _PREVIEW_STATE_HEADERS
        and lower != "set-cookie"
    )


def _deleted_header_names(
    temporal_response: HttpResponseBase,
    deleted_headers: Optional[Iterable[str]],
) -> set[str]:
    deleted = {name.lower() for name in (deleted_headers or ())}
    deleted.update(
        name.lower()
        for name in getattr(temporal_response, "_ninja_deleted_headers", ())
    )
    return deleted


def compose_response_metadata(
    response: HttpResponseBase,
    temporal_response: HttpResponseBase,
    *,
    deleted_headers: Optional[Iterable[str]] = None,
    include_ordinary_headers: bool = False,
    include_cookies: bool = True,
) -> HttpResponseBase:
    """Merge controlled metadata from ``temporal_response`` into ``response``.

    Header and cookie names already present on ``response`` are left alone,
    including expiration cookies produced by ``delete_cookie()``.  Headers
    the application explicitly deleted from either response are not copied
    back from the temporal response.

    ``include_ordinary_headers`` is used by the structured/streaming paths,
    where the temporal response is the base for the final representation.  On
    the native-response fast path only controlled receipt metadata is copied.
    """
    if response is temporal_response:
        return response

    deleted = _deleted_header_names(temporal_response, deleted_headers)
    explicitly_marked = {
        name.lower()
        for name in getattr(temporal_response, "_ninja_receipt_headers", ())
    }

    # Capture both sides once.  Some response subclasses/builders expose
    # lazily produced header views; composing must not iterate them twice.
    native_headers = {name.lower() for name, _ in response.items()}
    temporal_items = list(temporal_response.items())
    seen_temporal: set[str] = set()

    for name, value in temporal_items:
        lower = name.lower()
        if lower in native_headers or lower in deleted or lower == "set-cookie":
            continue
        controlled = lower in explicitly_marked or is_receipt_header(name)
        if not include_ordinary_headers and not controlled:
            continue

        # Django's header mapping keeps one value per key.  Repeated
        # comma-combinable fields are combined; singleton fields keep their
        # first temporal value.  Cookies below are the independent
        # ``Set-Cookie`` values.
        if lower in seen_temporal:
            if lower in _REPEATABLE_HEADERS:
                response[name] = f"{response[name]}, {value}"
            continue
        response[name] = value
        seen_temporal.add(lower)

    if not include_cookies:
        return response

    native_cookies = set(response.cookies.keys())
    for cookie_name, morsel in list(temporal_response.cookies.items()):
        if cookie_name in native_cookies:
            continue
        response.cookies[cookie_name] = morsel
        native_cookies.add(cookie_name)

    return response


# Header deletion is not observable after the fact on Django's response
# mapping.  Track ``ResponseHeaders.pop`` while a view runs so a header that
# the native response explicitly discarded is not restored from temporal
# state.  The wrapper only observes deletions inside an active operation and
# always delegates to Django's original implementation.
_DELETED_HEADERS: ContextVar[Optional[set[str]]] = ContextVar(
    "ninja_deleted_response_headers", default=None
)
_ORIGINAL_POP = ResponseHeaders.pop


def _tracked_pop(
    self: ResponseHeaders, key: str, default: Optional[str] = None
) -> Optional[str]:
    deleted = _DELETED_HEADERS.get()
    existed = key in self
    if deleted is not None and existed:
        deleted.add(str(key).lower())
    return _ORIGINAL_POP(self, key, default)


if not getattr(_ORIGINAL_POP, "_ninja_tracks_deletions", False):
    _tracked_pop._ninja_tracks_deletions = True  # type: ignore[attr-defined]
    ResponseHeaders.pop = _tracked_pop  # type: ignore[method-assign]


def begin_header_deletion_tracking() -> Token[Optional[set[str]]]:
    """Start recording headers explicitly removed during view execution."""
    return _DELETED_HEADERS.set(set())


def end_header_deletion_tracking(
    token: Token[Optional[set[str]]],
) -> frozenset[str]:
    """Stop recording and return the headers deleted by the view."""
    deleted = _DELETED_HEADERS.get()
    _DELETED_HEADERS.reset(token)
    return frozenset(deleted or ())
