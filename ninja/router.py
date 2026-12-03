import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Optional,
    Union,
    overload,
)

from django.urls import URLPattern
from django.urls import path as django_path
from django.utils.module_loading import import_string

from ninja.constants import NOT_SET, NOT_SET_TYPE
from ninja.decorators import DecoratorMode
from ninja.errors import ConfigError
from ninja.operation import PathView
from ninja.throttling import BaseThrottle
from ninja.types import TCallable, TSchemaClass
from ninja.utils import normalize_path, replace_path_param_notation
from ninja.webhooks import Webhook

if TYPE_CHECKING:
    from ninja import NinjaAPI  # pragma: no cover


__all__ = [
    "Router",
    "RouterMount",
    "BoundRouter",
    "TagLayer",
    "dedupe_tags",
    "resolve_tag_chain",
    "resolve_operation_tags",
]


@dataclass(frozen=True)
class TagLayer:
    """
    A single tag declaration on one concrete mount in a router tree.

    The three declaration states are encoded by ``tags``:

    * ``None``  - the argument was not declared (the layer is transparent);
    * ``[]``    - an explicit empty list: this mount opts out of every
      tag group inherited from outer mounts (a *clear*);
    * ``[...]`` - declared tag names.

    ``kind`` describes how the declaration combines with outer layers:

    * ``"mount"``  - the ``tags=`` argument of an ``add_router()`` call.
      A non-empty list is a local *replacement* of the inherited directory
      group (the parent category assigned to this mount);
    * ``"router"`` - the ``tags=`` constructor argument of the ``Router``
      template. Its labels *extend* the chain inherited from parent mounts
      (the historical accumulation behavior for router-owned tags).

    ``path`` is the real normalized mount path the declaration belongs to,
    so resolution diagnostics can always point at the concrete route tree
    rather than at a shared router class or name.
    """

    path: str
    kind: str
    tags: Optional[list[str]]
    source: str = ""

    @property
    def state(self) -> str:
        if self.tags is None:
            return "unset"
        if not self.tags:
            return "clear"
        return "replace" if self.kind == "mount" else "extend"


def dedupe_tags(tags: Iterable[str]) -> list[str]:
    """Return tag names in author-declaration order without repeating a name."""
    result: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        if tag not in seen:
            seen.add(tag)
            result.append(tag)
    return result


def coerce_tag_declaration(tags: Any, *, path: str, scope: str) -> Optional[list[str]]:
    """
    Validate a tag declaration and return a fresh list copy.

    ``None`` is the unset state; an empty list is the explicit-clear state.
    Invalid declarations raise ``ConfigError`` whose message names the real
    mount/route path, so tag configuration errors can be traced to the actual
    mount tree instead of a shared router template.
    """
    if tags is None:
        return None
    if isinstance(tags, str) or not isinstance(tags, (list, tuple)):
        raise ConfigError(
            f"Invalid tags declaration at {path} ({scope}): expected a list of "
            f"strings, an empty list to clear inherited tags, or None; got "
            f"{type(tags).__name__}."
        )
    normalized = list(tags)
    for index, tag in enumerate(normalized):
        if not isinstance(tag, str):
            raise ConfigError(
                f"Invalid tag at {path} ({scope})[{index}]: every tag must be a "
                f"string, got {type(tag).__name__}."
            )
    return normalized


def canonical_mount_path(prefix: str) -> str:
    """Normalize a mount prefix to a leading-slash path used in diagnostics."""
    return normalize_path("/" + (prefix or "")) or "/"


def resolve_tag_chain(layers: Iterable[TagLayer]) -> list[str]:
    """
    Resolve an outer-to-inner chain of mount tag declarations.

    Unset layers leave the current group untouched (inheritance); an explicit
    empty layer clears the group inherited from every outer mount; a mount
    declaration with names replaces the group at that point; a router's own
    tags extend the group. Equal tag names are collapsed while preserving the
    order in which authors declared them. The result is always a fresh list
    that never aliases a declaration stored on a shared Router template.
    """
    effective: list[str] = []
    for layer in layers:
        declared = layer.tags
        if declared is None:
            continue
        if len(declared) == 0:
            effective = []
        elif layer.kind == "mount":
            effective = dedupe_tags(declared)
        else:
            effective = dedupe_tags([*effective, *declared])
    return effective


def resolve_operation_tags(
    directory_tags: Optional[list[str]], operation_tags: Optional[list[str]]
) -> list[str]:
    """
    Resolve the final tags of one compiled operation.

    The operation's own ``tags=`` argument is the leaf declaration and keeps
    the historical precedence: ``None`` inherits the resolved mount chain,
    ``[]`` explicitly detaches the operation from the directory group, and a
    non-empty list overrides the inherited group. The result is de-duplicated
    and kept in declaration order.
    """
    if operation_tags is None:
        return list(directory_tags or [])
    if len(operation_tags) == 0:
        return []
    return dedupe_tags(operation_tags)


@dataclass
class RouterMount:
    """
    Configuration for how a Router template is mounted to an API.

    This class stores the mount-time configuration without mutating the
    original Router template, enabling router reuse across multiple APIs
    or multiple mount points within the same API.
    """

    template: "Router"
    prefix: str
    url_name_prefix: Optional[str] = None
    auth: Any = NOT_SET
    throttle: Any = NOT_SET
    tags: Optional[list[str]] = None
    inherited_decorators: list[tuple[Callable, DecoratorMode]] = field(
        default_factory=list
    )
    # Inherited auth/throttle/tags from parent routers (for nested router inheritance)
    inherited_auth: Any = NOT_SET
    inherited_throttle: Any = NOT_SET
    inherited_tags: Optional[list[str]] = None
    # Full outer-to-inner tag declaration chain for this concrete mount,
    # including this node's own mount/router declaration.
    tag_layers: list[TagLayer] = field(default_factory=list)


class BoundRouter:
    """
    A Router template bound to a specific API instance.

    Contains cloned operations with decorators applied. Each mount of a router
    creates a new BoundRouter instance, ensuring complete isolation between mounts.
    """

    def __init__(self, mount: RouterMount, api: "NinjaAPI") -> None:
        self.mount = mount
        self.template = mount.template
        self.api = api
        self.prefix = mount.prefix
        self.url_name_prefix = mount.url_name_prefix

        # Effective settings priority:
        # 1. mount override (from api.add_router auth/throttle/tags params on this specific mount)
        # 2. template's own settings (set on the Router itself)
        # 3. inherited from parent (for nested routers where parent has auth)
        if mount.auth is not NOT_SET:
            self.auth = mount.auth
        elif mount.template.auth is not NOT_SET:
            self.auth = mount.template.auth
        elif mount.inherited_auth is not NOT_SET:
            self.auth = mount.inherited_auth
        else:
            self.auth = NOT_SET

        if mount.throttle is not NOT_SET:
            self.throttle = mount.throttle
        elif mount.template.throttle is not NOT_SET:
            self.throttle = mount.template.throttle
        elif mount.inherited_throttle is not NOT_SET:
            self.throttle = mount.inherited_throttle
        else:
            self.throttle = NOT_SET

        # Tags are resolved from the full concrete mount chain (the API
        # registration, every nested add_router edge and this router's own
        # constructor declaration). The chain belongs to this mount occurrence
        # only: reusing the same Router template under another parent builds a
        # separate BoundRouter and never borrows this resolution or order.
        if mount.tag_layers:
            self.tag_layers: list[TagLayer] = list(mount.tag_layers)
        else:
            # Compatibility path for RouterMount objects constructed directly
            # (without the chain built by Router.build_routers): preserve the
            # previous mount-override / accumulated-tags resolution.
            legacy_layers: list[TagLayer] = []
            legacy_path = canonical_mount_path(mount.prefix)
            if mount.tags is not None:
                legacy_layers.append(
                    TagLayer(legacy_path, "mount", list(mount.tags), "mount.tags")
                )
            else:
                if mount.inherited_tags:
                    legacy_layers.append(
                        TagLayer(
                            legacy_path,
                            "router",
                            list(mount.inherited_tags),
                            "inherited_tags",
                        )
                    )
                if mount.template.tags is not None:
                    legacy_layers.append(
                        TagLayer(
                            legacy_path,
                            "router",
                            list(mount.template.tags),
                            "Router(tags=...)",
                        )
                    )
            self.tag_layers = legacy_layers
        self.tags: list[str] = resolve_tag_chain(self.tag_layers)

        # Clone operations and apply decorators
        self.path_operations: dict[str, PathView] = {}
        self._bind_operations()

    def _bind_operations(self) -> None:
        """Clone operations from template and apply effective settings."""
        effective_decorators = (
            self.mount.inherited_decorators + self.template._decorators
        )

        for path, path_view in self.template.path_operations.items():
            # Validate the author declarations against the real route paths
            # before cloning, so malformed tag values surface as a
            # path-annotated ConfigError instead of failing inside the clone.
            for template_operation in path_view.operations:
                route_path = normalize_path("/" + self.prefix + template_operation.path)
                coerce_tag_declaration(
                    template_operation.tags,
                    path=route_path,
                    scope=f"operation {template_operation.methods} tags=",
                )

            cloned_view = path_view.clone()

            for operation in cloned_view.operations:
                # Bind to API
                operation.api = self.api

                # Apply auth inheritance
                if operation.auth_param == NOT_SET:
                    if self.auth != NOT_SET:
                        operation._set_auth(self.auth)
                    elif self.api.auth != NOT_SET:
                        operation._set_auth(self.api.auth)

                # Apply throttle inheritance
                if operation.throttle_param == NOT_SET:
                    if self.api.throttle != NOT_SET:
                        throttle = self.api.throttle
                        operation.throttle_objects = (
                            isinstance(throttle, BaseThrottle)
                            and [throttle]
                            or throttle  # type: ignore
                        )
                    if self.throttle != NOT_SET:
                        throttle = self.throttle
                        operation.throttle_objects = (
                            isinstance(throttle, BaseThrottle)
                            and [throttle]
                            or throttle  # type: ignore
                        )

                # Resolve the leaf tag state. The cloned operation carries the
                # validated declaration (None = not declared, [] = explicit
                # clear, list = override); the mount chain supplies the
                # inherited directory tags. This writes only to the per-mount
                # clone, so the shared template and sibling mounts keep their
                # own declarations and order.
                operation.tags = resolve_operation_tags(self.tags, operation.tags)

                # Apply decorators (fresh application - no tracking needed)
                for decorator, mode in effective_decorators:
                    if mode == "view":
                        operation.run = decorator(operation.run)  # type: ignore
                    elif mode == "operation":
                        operation.view_func = decorator(operation.view_func)
                    else:
                        raise ValueError(
                            f"Invalid decorator mode: {mode}"
                        )  # pragma: no cover

            self.path_operations[path] = cloned_view

    def explain_tags(self) -> dict[str, Any]:
        """
        Explain how this mount's directory tags were resolved.

        The returned trace lists every declaration layer from the outermost
        API mount down to this router, each with its real normalized mount
        path and its inheritance/clear/replace/extend state. It is intended
        for diagnostics (for example when a tag grouping looks unexpected):
        the explanation always points at the concrete mount path instead of
        the shared router template or its class name.
        """
        return {
            "mount_path": canonical_mount_path(self.prefix),
            "directory_tags": list(self.tags),
            "layers": [
                {
                    "path": layer.path,
                    "kind": layer.kind,
                    "state": layer.state,
                    "tags": list(layer.tags) if layer.tags is not None else None,
                    "source": layer.source,
                }
                for layer in self.tag_layers
            ],
        }

    def urls_paths(self, prefix: str) -> Iterator[URLPattern]:
        """Generate URL patterns for this bound router."""
        prefix = replace_path_param_notation(prefix)
        for path, path_view in self.path_operations.items():
            path = replace_path_param_notation(path)
            route = "/".join([i for i in (prefix, path) if i])
            route = normalize_path(route)
            route = route.lstrip("/")

            for operation in path_view.operations:
                url_name = getattr(operation, "url_name", "")
                if not url_name:
                    url_name = self.api.get_operation_url_name(
                        operation, router=self.template
                    )
                    # Apply url_name_prefix if specified
                    if self.url_name_prefix and url_name:
                        url_name = f"{self.url_name_prefix}_{url_name}"

                yield django_path(route, path_view.get_view(), name=url_name)


class Router:
    def __init__(
        self,
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        tags: Optional[list[str]] = None,
        by_alias: Optional[bool] = None,
        exclude_unset: Optional[bool] = None,
        exclude_defaults: Optional[bool] = None,
        exclude_none: Optional[bool] = None,
    ) -> None:
        self._frozen = False
        self.auth = auth
        self.throttle = throttle
        self.tags = tags
        self.by_alias = by_alias
        self.exclude_unset = exclude_unset
        self.exclude_defaults = exclude_defaults
        self.exclude_none = exclude_none

        self.path_operations: dict[str, PathView] = {}
        self.webhooks: dict[str, Webhook] = {}
        self._routers: list[tuple[str, Router, Optional[list[str]]]] = []
        # (auth, throttle) passed to add_router(), aligned with self._routers
        self._router_overrides: list[tuple[Any, Any]] = []
        self._decorators: list[tuple[Callable, DecoratorMode]] = []

    def _freeze(self) -> None:
        """Mark router as frozen - no more modifications allowed."""
        self._frozen = True
        for _, child_router, _ in self._routers:
            child_router._freeze()

    def _check_not_frozen(self) -> None:
        """Raise error if attempting to modify a frozen router."""
        if self._frozen:
            raise ConfigError(
                "Cannot modify router after URLs have been generated. "
                "Routers become frozen when api.urls is accessed."
            )

    def get(
        self,
        path: str,
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        response: Any = NOT_SET,
        operation_id: Optional[str] = None,
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        deprecated: Optional[bool] = None,
        by_alias: Optional[bool] = None,
        exclude_unset: Optional[bool] = None,
        exclude_defaults: Optional[bool] = None,
        exclude_none: Optional[bool] = None,
        url_name: Optional[str] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> Callable[[TCallable], TCallable]:
        return self.api_operation(
            ["GET"],
            path,
            auth=auth,
            throttle=throttle,
            response=response,
            operation_id=operation_id,
            summary=summary,
            description=description,
            tags=tags,
            deprecated=deprecated,
            by_alias=by_alias,
            exclude_unset=exclude_unset,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            url_name=url_name,
            include_in_schema=include_in_schema,
            openapi_extra=openapi_extra,
        )

    def post(
        self,
        path: str,
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        response: Any = NOT_SET,
        operation_id: Optional[str] = None,
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        deprecated: Optional[bool] = None,
        by_alias: Optional[bool] = None,
        exclude_unset: Optional[bool] = None,
        exclude_defaults: Optional[bool] = None,
        exclude_none: Optional[bool] = None,
        url_name: Optional[str] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> Callable[[TCallable], TCallable]:
        return self.api_operation(
            ["POST"],
            path,
            auth=auth,
            throttle=throttle,
            response=response,
            operation_id=operation_id,
            summary=summary,
            description=description,
            tags=tags,
            deprecated=deprecated,
            by_alias=by_alias,
            exclude_unset=exclude_unset,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            url_name=url_name,
            include_in_schema=include_in_schema,
            openapi_extra=openapi_extra,
        )

    def delete(
        self,
        path: str,
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        response: Any = NOT_SET,
        operation_id: Optional[str] = None,
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        deprecated: Optional[bool] = None,
        by_alias: Optional[bool] = None,
        exclude_unset: Optional[bool] = None,
        exclude_defaults: Optional[bool] = None,
        exclude_none: Optional[bool] = None,
        url_name: Optional[str] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> Callable[[TCallable], TCallable]:
        return self.api_operation(
            ["DELETE"],
            path,
            auth=auth,
            throttle=throttle,
            response=response,
            operation_id=operation_id,
            summary=summary,
            description=description,
            tags=tags,
            deprecated=deprecated,
            by_alias=by_alias,
            exclude_unset=exclude_unset,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            url_name=url_name,
            include_in_schema=include_in_schema,
            openapi_extra=openapi_extra,
        )

    def patch(
        self,
        path: str,
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        response: Any = NOT_SET,
        operation_id: Optional[str] = None,
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        deprecated: Optional[bool] = None,
        by_alias: Optional[bool] = None,
        exclude_unset: Optional[bool] = None,
        exclude_defaults: Optional[bool] = None,
        exclude_none: Optional[bool] = None,
        url_name: Optional[str] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> Callable[[TCallable], TCallable]:
        return self.api_operation(
            ["PATCH"],
            path,
            auth=auth,
            throttle=throttle,
            response=response,
            operation_id=operation_id,
            summary=summary,
            description=description,
            tags=tags,
            deprecated=deprecated,
            by_alias=by_alias,
            exclude_unset=exclude_unset,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            url_name=url_name,
            include_in_schema=include_in_schema,
            openapi_extra=openapi_extra,
        )

    def put(
        self,
        path: str,
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        response: Any = NOT_SET,
        operation_id: Optional[str] = None,
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        deprecated: Optional[bool] = None,
        by_alias: Optional[bool] = None,
        exclude_unset: Optional[bool] = None,
        exclude_defaults: Optional[bool] = None,
        exclude_none: Optional[bool] = None,
        url_name: Optional[str] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> Callable[[TCallable], TCallable]:
        return self.api_operation(
            ["PUT"],
            path,
            auth=auth,
            throttle=throttle,
            response=response,
            operation_id=operation_id,
            summary=summary,
            description=description,
            tags=tags,
            deprecated=deprecated,
            by_alias=by_alias,
            exclude_unset=exclude_unset,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            url_name=url_name,
            include_in_schema=include_in_schema,
            openapi_extra=openapi_extra,
        )

    def api_operation(
        self,
        methods: list[str],
        path: str,
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        response: Any = NOT_SET,
        operation_id: Optional[str] = None,
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        deprecated: Optional[bool] = None,
        by_alias: Optional[bool] = None,
        exclude_unset: Optional[bool] = None,
        exclude_defaults: Optional[bool] = None,
        exclude_none: Optional[bool] = None,
        url_name: Optional[str] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> Callable[[TCallable], TCallable]:
        def decorator(view_func: TCallable) -> TCallable:
            self.add_api_operation(
                path,
                methods,
                view_func,
                auth=auth,
                throttle=throttle,
                response=response,
                operation_id=operation_id,
                summary=summary,
                description=description,
                tags=tags,
                deprecated=deprecated,
                by_alias=by_alias,
                exclude_unset=exclude_unset,
                exclude_defaults=exclude_defaults,
                exclude_none=exclude_none,
                url_name=url_name,
                include_in_schema=include_in_schema,
                openapi_extra=openapi_extra,
            )
            return view_func

        return decorator

    def add_api_operation(
        self,
        path: str,
        methods: list[str],
        view_func: Callable[..., Any],
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        response: Any = NOT_SET,
        operation_id: Optional[str] = None,
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        deprecated: Optional[bool] = None,
        by_alias: Optional[bool] = None,
        exclude_unset: Optional[bool] = None,
        exclude_defaults: Optional[bool] = None,
        exclude_none: Optional[bool] = None,
        url_name: Optional[str] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> None:
        self._check_not_frozen()
        path = re.sub(r"\{uuid:(\w+)\}", r"{uuidstr:\1}", path, flags=re.IGNORECASE)
        # django by default convert strings to UUIDs
        # but we want to keep them as strings to let pydantic handle conversion/validation
        # if user wants UUID object
        # uuidstr is custom registered converter

        # No decoration here - will be done in build_routers

        if path not in self.path_operations:
            path_view = PathView()
            self.path_operations[path] = path_view
        else:
            path_view = self.path_operations[path]

        by_alias = by_alias is None and self.by_alias or by_alias
        exclude_unset = exclude_unset is None and self.exclude_unset or exclude_unset
        exclude_defaults = (
            exclude_defaults is None and self.exclude_defaults or exclude_defaults
        )
        exclude_none = exclude_none is None and self.exclude_none or exclude_none

        path_view.add_operation(
            path=path,
            methods=methods,
            view_func=view_func,
            auth=auth,
            throttle=throttle,
            response=response,
            operation_id=operation_id,
            summary=summary,
            description=description,
            tags=tags,
            deprecated=deprecated,
            by_alias=by_alias,
            exclude_unset=exclude_unset,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            url_name=url_name,
            include_in_schema=include_in_schema,
            openapi_extra=openapi_extra,
        )
        # Note: API binding is now done via BoundRouter when urls are generated

        return None

    def urls_paths(
        self, prefix: str, api: Optional["NinjaAPI"] = None
    ) -> Iterator[URLPattern]:
        """
        Generate URL patterns for this router.

        Note: This method is primarily for internal use. For mounting routers to APIs,
        use NinjaAPI.add_router() which handles proper binding via BoundRouter.

        Args:
            prefix: URL prefix for all paths
            api: Optional API instance for generating URL names (for backward compat)
        """
        # Ensure decorators are applied before generating URLs
        self._apply_decorators_to_operations()

        prefix = replace_path_param_notation(prefix)
        for path, path_view in self.path_operations.items():
            for operation in path_view.operations:
                path = replace_path_param_notation(path)
                route = "/".join([i for i in (prefix, path) if i])
                # to skip lot of checks we simply treat double slash as a mistake:
                route = normalize_path(route)
                route = route.lstrip("/")

                url_name = getattr(operation, "url_name", "")
                if not url_name and api:
                    url_name = api.get_operation_url_name(operation, router=self)

                yield django_path(route, path_view.get_view(), name=url_name)

    @overload
    def webhook(self, name: TSchemaClass) -> TSchemaClass: ...

    @overload
    def webhook(
        self,
        name: Optional[str] = None,
        *,
        method: str = "POST",
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        operation_id: Optional[str] = None,
        deprecated: Optional[bool] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> Callable[[TSchemaClass], TSchemaClass]: ...

    def webhook(
        self,
        name: Union[str, TSchemaClass, None] = None,
        *,
        method: str = "POST",
        summary: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        operation_id: Optional[str] = None,
        deprecated: Optional[bool] = None,
        include_in_schema: bool = True,
        openapi_extra: Optional[dict[str, Any]] = None,
    ) -> Union[TSchemaClass, Callable[[TSchemaClass], TSchemaClass]]:
        """
        Register a Schema class as the payload of a webhook your API sends.
        Can be used as ``@router.webhook``, ``@router.webhook()`` or
        ``@router.webhook("order.paid")`` - name defaults to the class name.

        Webhooks are only documented (in the OpenAPI ``webhooks`` section),
        Django Ninja does not send them.
        """
        if isinstance(name, type):  # used without parentheses: @router.webhook
            return self.webhook()(name)

        def decorator(schema: TSchemaClass) -> TSchemaClass:
            self.add_webhook(
                Webhook(
                    schema,
                    name,
                    method=method,
                    summary=summary,
                    description=description,
                    tags=tags,
                    operation_id=operation_id,
                    deprecated=deprecated,
                    include_in_schema=include_in_schema,
                    openapi_extra=openapi_extra,
                )
            )
            return schema

        return decorator

    def add_webhook(self, webhook: Webhook) -> None:
        if webhook.name in self.webhooks:
            raise ConfigError(f'Webhook "{webhook.name}" is already registered')
        self.webhooks[webhook.name] = webhook

    def add_router(
        self,
        prefix: str,
        router: Union["Router", str],
        *,
        auth: Any = NOT_SET,
        throttle: Union[BaseThrottle, list[BaseThrottle], NOT_SET_TYPE] = NOT_SET,
        tags: Optional[list[str]] = None,
    ) -> None:
        self._check_not_frozen()

        if isinstance(router, str):
            router = import_string(router)
            assert isinstance(router, Router)

        # Store child router with its mount-time configuration.
        # Auth/throttle/tags overrides are kept per mount (not written to the child
        # template), so a child reused under several parents stays isolated.
        self._routers.append((prefix, router, tags))
        self._router_overrides.append((auth, throttle))

    def add_decorator(
        self,
        decorator: Callable,
        mode: DecoratorMode = "operation",
    ) -> None:
        """
        Add a decorator to be applied to all operations in this router.

        Args:
            decorator: The decorator function to apply
            mode: "operation" (default) applies after validation,
                  "view" applies before validation
        """
        self._check_not_frozen()
        if mode not in ("view", "operation"):
            raise ValueError(f"Invalid decorator mode: {mode}")
        self._decorators.append((decorator, mode))

    def build_routers(
        self,
        prefix: str,
        inherited_decorators: Optional[list[tuple[Callable, DecoratorMode]]] = None,
        inherited_auth: Any = NOT_SET,
        inherited_throttle: Any = NOT_SET,
        inherited_tags: Optional[list[str]] = None,
        mount_auth: Any = NOT_SET,
        mount_throttle: Any = NOT_SET,
        mount_tags: Optional[list[str]] = None,
        tag_layers: Optional[list[TagLayer]] = None,
    ) -> list[RouterMount]:
        """
        Build mount configurations for this router and all child routers.

        This method does NOT mutate any router state - it returns a list of
        RouterMount objects that describe how to bind routers to an API.

        Args:
            prefix: The URL prefix for this router
            inherited_decorators: Decorators inherited from parent routers/API
            inherited_auth: Auth inherited from parent routers
            inherited_throttle: Throttle inherited from parent routers
            inherited_tags: Tags inherited from parent routers
            mount_auth: Auth override from add_router() for this mount; beats self.auth
            mount_throttle: Throttle override from add_router() for this mount
            mount_tags: Tags declaration from the add_router() call that mounts
                this router (None = not declared, [] = explicit clear, list =
                local replacement of the inherited directory group)
            tag_layers: Outer-to-inner tag declaration chain from ancestor
                mounts; extended with this node's declaration and passed down

        Returns:
            List of RouterMount configurations for this router and all descendants
        """
        if inherited_decorators is None:
            inherited_decorators = []

        # Build the full tag chain for this concrete mount. ``tag_layers``
        # carries the ancestor declarations; this node contributes exactly one
        # layer: the mounting edge's tags when add_router(tags=...) was used
        # (mount scope: replace/clear and it supersedes the Router constructor
        # tags for this mount), otherwise the Router's own constructor tags
        # (router scope: extend/clear the inherited chain).
        node_tag_layers: list[TagLayer] = list(tag_layers or [])
        mount_path = canonical_mount_path(prefix)
        declared_mount_tags = coerce_tag_declaration(
            mount_tags, path=mount_path, scope="add_router(tags=...) mount"
        )
        declared_router_tags = coerce_tag_declaration(
            self.tags, path=mount_path, scope="Router(tags=...) constructor"
        )
        if declared_mount_tags is not None:
            node_tag_layers.append(
                TagLayer(
                    path=mount_path,
                    kind="mount",
                    tags=declared_mount_tags,
                    source=f"add_router({prefix!r}, tags=...)",
                )
            )
        elif declared_router_tags is not None:
            node_tag_layers.append(
                TagLayer(
                    path=mount_path,
                    kind="router",
                    tags=declared_router_tags,
                    source=f"Router(tags=...) mounted at {prefix!r}",
                )
            )
        # Create mount configuration for this router
        mount = RouterMount(
            template=self,
            prefix=prefix,
            inherited_decorators=list(inherited_decorators),
            inherited_auth=inherited_auth,
            inherited_throttle=inherited_throttle,
            inherited_tags=inherited_tags,
            tags=declared_mount_tags,
            tag_layers=node_tag_layers,
        )

        # Calculate values to pass to children
        child_decorators = inherited_decorators + self._decorators

        # For auth/throttle, the effective value is used for children:
        # priority: mount override > this router's own setting > inherited
        child_auth = next(
            (a for a in (mount_auth, self.auth) if a is not NOT_SET), inherited_auth
        )
        child_throttle = next(
            (t for t in (mount_throttle, self.throttle) if t is not NOT_SET),
            inherited_throttle,
        )

        # Build mounts for child routers
        child_mounts: list[RouterMount] = []
        for (child_prefix, child_router, child_mount_tags), (
            child_mount_auth,
            child_mount_throttle,
        ) in zip(self._routers, self._router_overrides):
            child_path = normalize_path("/".join((prefix, child_prefix))).lstrip("/")
            mounts = child_router.build_routers(
                child_path,
                child_decorators,
                child_auth,
                child_throttle,
                mount_auth=child_mount_auth,
                mount_throttle=child_mount_throttle,
                mount_tags=child_mount_tags,
                tag_layers=node_tag_layers,
            )
            # Apply mount-level overrides to the first mount (the child router itself)
            if child_mount_auth is not NOT_SET:
                mounts[0].auth = child_mount_auth
            if child_mount_throttle is not NOT_SET:
                mounts[0].throttle = child_mount_throttle
            child_mounts.extend(mounts)

        return [mount, *child_mounts]

    def _apply_decorators_to_operations(self) -> None:
        """Apply all stored decorators to operations in this router"""
        for path_view in self.path_operations.values():
            for operation in path_view.operations:
                # Track what decorators have already been applied to avoid duplicates
                applied_decorators = getattr(operation, "_applied_decorators", [])

                # Apply decorators that haven't been applied yet
                for decorator, mode in self._decorators:
                    if (decorator, mode) not in applied_decorators:
                        if mode == "view":
                            operation.run = decorator(operation.run)  # type: ignore
                        elif mode == "operation":
                            operation.view_func = decorator(operation.view_func)
                        else:
                            raise ValueError(
                                f"Invalid decorator mode: {mode}"
                            )  # pragma: no cover
                        applied_decorators.append((decorator, mode))

                # Store what decorators have been applied
                operation._applied_decorators = applied_decorators  # type: ignore[attr-defined]
