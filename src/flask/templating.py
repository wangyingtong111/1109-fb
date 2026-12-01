from __future__ import annotations

import typing as t
import weakref
from contextvars import ContextVar

from jinja2 import BaseLoader
from jinja2 import Environment as BaseEnvironment
from jinja2 import Template
from jinja2 import TemplateNotFound

from .ctx import AppContext
from .globals import app_ctx
from .helpers import stream_with_context
from .signals import before_render_template
from .signals import template_rendered

if t.TYPE_CHECKING:  # pragma: no cover
    from .sansio.app import App
    from .sansio.scaffold import Scaffold


_scope_unset = object()
_template_scope_var: ContextVar[object | tuple[str, ...] | None] = ContextVar(
    "flask.template_scope", default=_scope_unset
)


def _resolve_template_scope(
    app: App,
    value: bool | str | t.Iterable[str] | None,
) -> object | tuple[str, ...] | None:
    """Turn a user supplied template scope into loader names."""
    if value is None:
        return _scope_unset

    if value is True:
        return None

    if value is False:
        return ()

    if isinstance(value, str):
        return None if value == "*" else (value,)

    try:
        items = iter(value)
    except TypeError:
        object_names = [
            name for name, blueprint in app.blueprints.items() if blueprint is value
        ]

        if object_names:
            return tuple(object_names)

        raise TypeError("_template_scope must be a name or iterable of names") from None

    names: list[str] = []
    seen: set[str] = set()

    for item in items:
        if isinstance(item, str):
            item_names = [item]
        else:
            item_names = [
                name for name, blueprint in app.blueprints.items() if blueprint is item
            ]

        for name in item_names:
            if name not in seen:
                seen.add(name)
                names.append(name)

    return tuple(names)


def _current_template_scope(app: App) -> tuple[str, ...] | None:
    """Return the template lookup scope active for the current request.

    ``None`` means use the legacy global loader order. A tuple contains
    the registered mount names that are local to the current request,
    from the innermost blueprint outwards. The application loader is
    always considered after those names.
    """
    override = _template_scope_var.get()

    if override is not _scope_unset:
        return t.cast("tuple[str, ...] | None", override)

    try:
        ctx = app_ctx._get_current_object()
    except RuntimeError:
        return None

    if not ctx.has_request:
        return None

    names = ctx.request.blueprints
    return tuple(names) if names else None


def _default_template_ctx_processor() -> dict[str, t.Any]:
    """Default template context processor.  Replaces the ``request`` and ``g``
    proxies with their concrete objects for faster access.
    """
    ctx = app_ctx._get_current_object()
    rv: dict[str, t.Any] = {"g": ctx.g}

    if ctx.has_request:
        rv["request"] = ctx.request
        # The session proxy cannot be replaced, accessing it gets
        # RequestContext.session, which sets session.accessed.

    return rv


class Environment(BaseEnvironment):
    """Works like a regular Jinja environment but has some additional
    knowledge of how Flask's blueprint works so that it can prepend the
    name of the blueprint to referenced templates if necessary.
    """

    def __init__(self, app: App, **options: t.Any) -> None:
        if "loader" not in options:
            options["loader"] = app.create_global_jinja_loader()
        BaseEnvironment.__init__(self, **options)
        self.app = app

    def _load_template(
        self, name: str, globals: t.MutableMapping[str, t.Any] | None
    ) -> Template:
        scope = _current_template_scope(self.app)

        if scope is None:
            return super()._load_template(name, globals)

        if self.loader is None:
            raise TypeError("no loader for this environment specified")

        cache_key = (weakref.ref(self.loader), scope, name)

        if self.cache is not None:
            template = self.cache.get(cache_key)

            if template is not None and (
                not self.auto_reload or template.is_up_to_date
            ):
                if globals:
                    template.globals.update(globals)

                return template  # type: ignore[no-any-return]

        template = self.loader.load(self, name, self.make_globals(globals))

        if self.cache is not None:
            self.cache[cache_key] = template

        return template


class DispatchingJinjaLoader(BaseLoader):
    """A loader that looks for templates in the application and all
    the blueprint folders.
    """

    def __init__(self, app: App) -> None:
        self.app = app

    def get_source(
        self, environment: BaseEnvironment, template: str
    ) -> tuple[str, str | None, t.Callable[[], bool] | None]:
        if self.app.config["EXPLAIN_TEMPLATE_LOADING"]:
            return self._get_source_explained(environment, template)
        return self._get_source_fast(environment, template)

    def _get_source_explained(
        self, environment: BaseEnvironment, template: str
    ) -> tuple[str, str | None, t.Callable[[], bool] | None]:
        attempts = []
        rv: tuple[str, str | None, t.Callable[[], bool] | None] | None
        trv: None | (tuple[str, str | None, t.Callable[[], bool] | None]) = None

        for srcobj, loader in self._iter_loaders(template):
            try:
                rv = loader.get_source(environment, template)
                if trv is None:
                    trv = rv
            except TemplateNotFound:
                rv = None
            attempts.append((loader, srcobj, rv))

        if trv is None:
            attempts = []

            for srcobj, loader in self._iter_loaders_all(template):
                try:
                    rv = loader.get_source(environment, template)
                except TemplateNotFound:
                    rv = None

                attempts.append((loader, srcobj, rv))

        from .debughelpers import explain_template_loading_attempts

        explain_template_loading_attempts(self.app, template, attempts)

        if trv is not None:
            return trv
        raise TemplateNotFound(template)

    def _get_source_fast(
        self, environment: BaseEnvironment, template: str
    ) -> tuple[str, str | None, t.Callable[[], bool] | None]:
        for _srcobj, loader in self._iter_loaders(template):
            try:
                return loader.get_source(environment, template)
            except TemplateNotFound:
                continue
        raise TemplateNotFound(template)

    def _iter_loaders(self, template: str) -> t.Iterator[tuple[Scaffold, BaseLoader]]:
        scope = _current_template_scope(self.app)

        if scope is None:
            yield from self._iter_loaders_all(template)
            return

        seen: set[str] = set()

        for name in scope:
            blueprint = self.app.blueprints.get(name)

            if blueprint is None or name in seen:
                continue

            seen.add(name)
            loader = blueprint.jinja_loader

            if loader is not None:
                yield blueprint, loader

        loader = self.app.jinja_loader

        if loader is not None:
            yield self.app, loader

    def _iter_loaders_all(
        self, template: str
    ) -> t.Iterator[tuple[Scaffold, BaseLoader]]:
        loader = self.app.jinja_loader
        if loader is not None:
            yield self.app, loader

        for blueprint in self.app.iter_blueprints():
            loader = blueprint.jinja_loader
            if loader is not None:
                yield blueprint, loader

    def list_templates(self) -> list[str]:
        result = set()
        loader = self.app.jinja_loader
        if loader is not None:
            result.update(loader.list_templates())

        for blueprint in self.app.iter_blueprints():
            loader = blueprint.jinja_loader
            if loader is not None:
                for template in loader.list_templates():
                    result.add(template)

        return list(result)


def _render(ctx: AppContext, template: Template, context: dict[str, t.Any]) -> str:
    app = ctx.app
    app.update_template_context(ctx, context)
    before_render_template.send(
        app, _async_wrapper=app.ensure_sync, template=template, context=context
    )
    rv = template.render(context)
    template_rendered.send(
        app, _async_wrapper=app.ensure_sync, template=template, context=context
    )
    return rv


def render_template(
    template_name_or_list: str | Template | list[str | Template],
    *,
    _template_scope: bool | str | t.Iterable[str] | None = None,
    **context: t.Any,
) -> str:
    """Render a template by name with the given context.

    :param template_name_or_list: The name of the template to render. If
        a list is given, the first name to exist will be rendered.
    :param context: The variables to make available in the template.
    :param _template_scope: Select a different local template scope. By
        default, a view in a blueprint searches its mount and then the
        application. ``True`` restores the global app-then-blueprints
        order, ``False`` searches only the application, and a name or
        iterable of registered mount names searches those mounts before
        the application.
    """
    ctx = app_ctx._get_current_object()
    scope = _resolve_template_scope(ctx.app, _template_scope)
    token = _template_scope_var.set(scope)

    try:
        template = ctx.app.jinja_env.get_or_select_template(template_name_or_list)
        return _render(ctx, template, context)
    finally:
        _template_scope_var.reset(token)


def render_template_string(
    source: str,
    *,
    _template_scope: bool | str | t.Iterable[str] | None = None,
    **context: t.Any,
) -> str:
    """Render a template from the given source string with the given
    context.

    :param source: The source code of the template to render.
    :param context: The variables to make available in the template.
    :param _template_scope: Select a different local template scope. See
        :func:`render_template`.
    """
    ctx = app_ctx._get_current_object()
    scope = _resolve_template_scope(ctx.app, _template_scope)
    token = _template_scope_var.set(scope)

    try:
        template = ctx.app.jinja_env.from_string(source)
        return _render(ctx, template, context)
    finally:
        _template_scope_var.reset(token)


def _stream(
    ctx: AppContext, template: Template, context: dict[str, t.Any]
) -> t.Iterator[str]:
    app = ctx.app
    app.update_template_context(ctx, context)
    before_render_template.send(
        app, _async_wrapper=app.ensure_sync, template=template, context=context
    )

    def generate() -> t.Iterator[str]:
        yield from template.generate(context)
        template_rendered.send(
            app, _async_wrapper=app.ensure_sync, template=template, context=context
        )

    return stream_with_context(generate())


def stream_template(
    template_name_or_list: str | Template | list[str | Template],
    *,
    _template_scope: bool | str | t.Iterable[str] | None = None,
    **context: t.Any,
) -> t.Iterator[str]:
    """Render a template by name with the given context as a stream.
    This returns an iterator of strings, which can be used as a
    streaming response from a view.

    :param template_name_or_list: The name of the template to render. If
        a list is given, the first name to exist will be rendered.
    :param context: The variables to make available in the template.
    :param _template_scope: Select a different local template scope. See
        :func:`render_template`.

    .. versionadded:: 2.2
    """
    ctx = app_ctx._get_current_object()
    scope = _resolve_template_scope(ctx.app, _template_scope)
    token = _template_scope_var.set(scope)

    try:
        template = ctx.app.jinja_env.get_or_select_template(template_name_or_list)
        rv = _stream(ctx, template, context)
    finally:
        _template_scope_var.reset(token)

    return _stream_in_scope(rv, scope)


def stream_template_string(
    source: str,
    *,
    _template_scope: bool | str | t.Iterable[str] | None = None,
    **context: t.Any,
) -> t.Iterator[str]:
    """Render a template from the given source string with the given
    context as a stream. This returns an iterator of strings, which can
    be used as a streaming response from a view.

    :param source: The source code of the template to render.
    :param context: The variables to make available in the template.
    :param _template_scope: Select a different local template scope. See
        :func:`render_template`.

    .. versionadded:: 2.2
    """
    ctx = app_ctx._get_current_object()
    scope = _resolve_template_scope(ctx.app, _template_scope)
    token = _template_scope_var.set(scope)

    try:
        template = ctx.app.jinja_env.from_string(source)
        rv = _stream(ctx, template, context)
    finally:
        _template_scope_var.reset(token)

    return _stream_in_scope(rv, scope)


def _stream_in_scope(
    iterator: t.Iterator[str], scope: object | tuple[str, ...] | None
) -> t.Iterator[str]:
    token = _template_scope_var.set(scope)

    try:
        yield from iterator
    finally:
        _template_scope_var.reset(token)
