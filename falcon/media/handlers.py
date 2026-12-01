from __future__ import annotations

from collections import UserDict
from collections.abc import Mapping
from collections.abc import Sequence
import functools
from typing import (
    Any,
    cast,
    Literal,
    NoReturn,
    Optional,
    overload,
    Protocol,
)

from falcon import errors
from falcon._typing import DeserializeSync
from falcon._typing import SerializeSync
from falcon.constants import MEDIA_JSON
from falcon.constants import MEDIA_MULTIPART
from falcon.constants import MEDIA_URLENCODED
from falcon.constants import PYPY
from falcon.media.base import BaseHandler
from falcon.media.base import BinaryBaseHandlerWS
from falcon.media.json import JSONHandler
from falcon.media.multipart import MultipartFormHandler
from falcon.media.multipart import MultipartParseOptions
from falcon.media.urlencoded import URLEncodedFormHandler
from falcon.util import mediatypes
from falcon.util import misc


class MissingDependencyHandler(BinaryBaseHandlerWS):
    """Placeholder handler that always raises an error.

    This handler is used by the framework for media types that require an
    external dependency that can not be found.
    """

    def __init__(self, handler: str, library: str) -> None:
        self._msg = ('The {} requires the {} library, which is not installed.').format(
            handler, library
        )

    def _raise(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise RuntimeError(self._msg)

    # TODO(kgriffs): Add support for async later if needed.
    serialize = deserialize = _raise


_ResolverMethodReturnTuple = tuple[
    BaseHandler, Optional[SerializeSync], Optional[DeserializeSync]
]


class ResolverMethod(Protocol):
    @overload
    def __call__(
        self, media_type: str | None, default: str, raise_not_found: Literal[False]
    ) -> tuple[None, None, None] | _ResolverMethodReturnTuple: ...

    @overload
    def __call__(
        self,
        media_type: str | None,
        default: str,
        raise_not_found: Literal[True] = ...,
    ) -> _ResolverMethodReturnTuple: ...

    def __call__(
        self, media_type: str | None, default: str, raise_not_found: bool = True
    ) -> tuple[None, None, None] | _ResolverMethodReturnTuple: ...


class Handlers(UserDict[str, BaseHandler]):
    """A :class:`dict`-like object that manages Internet media type handlers.

    Handler keys may include a ``version`` parameter to register separate
    handlers for multiple versions of the same base media type. When an
    explicit version is present in the request or response Content-Type, only
    handlers registered for that version are considered.
    """

    data: dict[str, BaseHandler]

    def __init__(self, initial: Mapping[str, BaseHandler] | None = None) -> None:
        self._resolve: ResolverMethod = self._create_resolver()

        handlers: Mapping[str, BaseHandler] = initial or {
            MEDIA_JSON: JSONHandler(),
            MEDIA_MULTIPART: MultipartFormHandler(),
            MEDIA_URLENCODED: URLEncodedFormHandler(),
        }

        # NOTE(jmvrbanac): Directly calling UserDict as it's not inheritable.
        # Also, this results in self.update(...) being called.
        UserDict.__init__(self, handlers)

    def __setitem__(self, key: str, value: BaseHandler) -> None:
        super().__setitem__(key, value)

        # NOTE(kgriffs): When the mapping changes, we do not want to use a
        #   cached handler from the previous mapping, in case it was
        #   replaced.
        self._resolve.cache_clear()  # type: ignore[attr-defined]

    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)

        # NOTE(kgriffs): Similar to __setitem__(), we need to avoid resolving
        #   to a cached handler that was removed.
        self._resolve.cache_clear()  # type: ignore[attr-defined]

    def _create_resolver(self) -> ResolverMethod:
        # PERF(kgriffs): Under PyPy the LRU is relatively expensive as compared
        #   to the common case of the self.data lookup succeeding. Using
        #   _lru_cache_for_simple_logic() takes this into account by essentially
        #   creating a nop but also decorating the method with a dummy
        #   cache_clear().
        # PERF(kgriffs): Most apps will probably only use one or two media handlers,
        #   but we use maxsize=64 to give us some wiggle room just in case someone
        #   is using versioned media types or something, and to cover various
        #   combinations of the method args. We may need to tune this later.
        @misc._lru_cache_for_simple_logic(maxsize=64)
        def resolve(
            media_type: str | None, default: str, raise_not_found: bool = True
        ) -> tuple[None, None, None] | _ResolverMethodReturnTuple:
            if media_type == '*/*' or not media_type:
                media_type = default

            try:
                version = _parse_version(media_type)
            except errors.HTTPUnsupportedMediaType:
                if raise_not_found:
                    raise

                return None, None, None

            if version is None:
                default_version = _parse_version(default)
                if (
                    default_version is not None
                    and _media_type_base(media_type) == _media_type_base(default)
                ):
                    version = default_version

            # NOTE(kgriffs): Wrap keys in a tuple to make them hashable.
            matched_type = _best_match(media_type, tuple(self.data.keys()), version)

            if not matched_type:
                if raise_not_found:
                    if version is None:
                        description = (
                            '{0} is an unsupported media type.'.format(media_type)
                        )
                    else:
                        description = (
                            '{0} uses an unsupported version.'.format(media_type)
                        )

                    raise errors.HTTPUnsupportedMediaType(
                        description=description
                    )

                return None, None, None

            handler = self.data[matched_type]

            return (
                handler,
                getattr(handler, '_serialize_sync', None),
                getattr(handler, '_deserialize_sync', None),
            )

        return cast(ResolverMethod, resolve)

    def copy(self) -> Handlers:
        """Create a shallow copy of this instance of handlers.

        The resulting copy contains the same keys and values, but it can be
        customized separately without affecting the original object.

        Returns:
            A shallow copy of handlers.

        .. versionadded:: 4.0
        """
        # NOTE(vytas): In the unlikely case we are dealing with a subclass,
        #   return the matching type.
        handlers_cls = type(self)
        return handlers_cls(self.data)


def _best_match(
    media_type: str, all_media_types: Sequence[str], version: str | None = None
) -> str | None:
    result = None
    best_score = None

    try:
        media_range = mediatypes._parse_media_ranges(media_type)[0]
    except ValueError:
        return None

    for registered_type in all_media_types:
        try:
            _, params = mediatypes.parse_header(registered_type)
            if params.get('version') != version:
                continue

            candidate = mediatypes._parse_media_type(registered_type)
            score = media_range.match_score(candidate)
        except ValueError:
            continue

        specificity = score[:4]
        if score[4] > 0.0 and (best_score is None or specificity > best_score):
            result = registered_type
            best_score = specificity

    return result


def _parse_version(media_type: str | None) -> str | None:
    if not media_type:
        return None

    parts = mediatypes._parse_param_old_stdlib(';' + media_type)
    next(parts)

    versions = []
    for part in parts:
        name, separator, value = part.partition('=')
        if separator and name.strip().lower() == 'version':
            versions.append(_unquote_header_value(value.strip()))

    if not versions:
        return None

    version = versions[0]
    if any(candidate != version for candidate in versions[1:]):
        raise errors.HTTPUnsupportedMediaType(
            description='Conflicting version parameters are not supported.'
        )

    return version


def _media_type_base(media_type: str) -> str:
    return mediatypes.parse_header(media_type)[0].lower()


def _unquote_header_value(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
        value = value.replace('\\\\', '\\').replace('\\"', '"')

    return value


if PYPY:
    # NOTE(kgriffs): The most common case for resolve() is that the
    #   direct self.data shortcut will succeed. In this case, the LRU
    #   lookup for resolve() is actually slower under PyPy than just
    #   executing the method's body each time.
    #
    #   However, if the shortcut does not succeed, invoking best_match()
    #   is relatively expensive, so it does make sense to use an LRU
    #   in that case.
    _best_match = functools.lru_cache(maxsize=64)(_best_match)  # pragma: nocover


# NOTE(vytas): An ugly way to work around circular imports.
MultipartParseOptions._DEFAULT_HANDLERS = Handlers(
    {
        MEDIA_JSON: JSONHandler(),
        MEDIA_URLENCODED: URLEncodedFormHandler(),
    }
)
