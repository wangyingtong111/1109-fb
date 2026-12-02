from __future__ import annotations

from typing import Any, TYPE_CHECKING

from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest

from waffle.defaults import UNDETERMINED, UNCONFIGURED
from waffle.utils import get_setting
from django.apps import apps as django_apps

if TYPE_CHECKING:
    from waffle.models import AbstractBaseFlag, AbstractBaseSample, AbstractBaseSwitch

__version__ = '5.0.0'


def flag_is_active(request: HttpRequest, flag_name: str, read_only: bool = False) -> bool | str | None:
    """Return the flag value for a normal request.

    Normal requests keep the historical boolean/default behavior, including
    auto-registration when ``CREATE_MISSING_FLAGS`` is enabled.  A read-only
    request never writes a registration: an unknown flag is reported as
    ``UNCONFIGURED`` so callers can distinguish it from an explicit ``False``.
    """
    model = get_waffle_flag_model()
    flag = model.get_for_preview(flag_name) if read_only else model.get(flag_name)

    if not flag.pk:
        flag._log_missing()
        if read_only:
            return UNCONFIGURED
        if get_setting('CREATE_MISSING_FLAGS'):
            flag._register_missing()
        return get_setting('FLAG_DEFAULT')

    return flag.is_active(request, read_only=read_only)


def preview_flag_value(request: HttpRequest, flag_name: str, changes: object = None, **kwargs: object) -> Any:
    """Return only the previewed boolean/sentinel value."""
    return preview_flag(request, flag_name, changes=changes, as_value=True, **kwargs)


def switch_is_active(switch_name: str) -> bool:
    switch = get_waffle_switch_model().get(switch_name)
    return switch.is_active()


def sample_is_active(sample_name: str) -> bool:
    sample = get_waffle_sample_model().get(sample_name)
    return sample.is_active()


def get_waffle_flag_model() -> type[AbstractBaseFlag]:
    return get_waffle_model('FLAG_MODEL')


def get_waffle_switch_model() -> type[AbstractBaseSwitch]:
    return get_waffle_model('SWITCH_MODEL')


def get_waffle_sample_model() -> type[AbstractBaseSample]:
    return get_waffle_model('SAMPLE_MODEL')


def get_waffle_model(setting_name: str) -> (
    type[AbstractBaseFlag | AbstractBaseSwitch | AbstractBaseSample]
):
    """
    Returns the waffle Flag model that is active in this project.
    """
    default_model = {
        'FLAG_MODEL': 'waffle.Flag',
        'SWITCH_MODEL': 'waffle.Switch',
        'SAMPLE_MODEL': 'waffle.Sample',
    }

    # Add backwards compatibility by not requiring adding of model setting
    # for everyone who upgrades.  At some point it would be helpful to
    # require this to be defined explicitly, but no for now, to remove
    # pain from upgrading.
    default = default_model[setting_name]
    flag_model_name = get_setting(setting_name, default)

    try:
        return django_apps.get_model(flag_model_name)
    except ValueError:
        raise ImproperlyConfigured(f"WAFFLE_{setting_name} must be of the form 'app_label.model_name'")
    except LookupError:
        raise ImproperlyConfigured(
            f"WAFFLE_{setting_name} refers to model '{flag_model_name}' that has not been installed"
        )


def preview_flag(
    request: HttpRequest,
    flag_name: str,
    changes: object = None,
    **kwargs: object,
) -> Any:
    """Preview a flag without creating records, cookies, or cache entries."""
    from waffle.preview import preview_flag as _preview_flag  # noqa: PLC0415

    return _preview_flag(request, flag_name, changes=changes, **kwargs)


def flag_preview(
    request: HttpRequest,
    flag_name: str,
    changes: object = None,
    **kwargs: object,
) -> Any:
    """Alias for :func:`preview_flag`."""
    return preview_flag(request, flag_name, changes=changes, **kwargs)


def preview_switch(switch_name: str, changes: object = None) -> Any:
    """Preview a switch without creating or caching a missing record."""
    from waffle.preview import preview_switch as _preview_switch  # noqa: PLC0415

    return _preview_switch(switch_name, changes=changes)


def preview_sample(sample_name: str, changes: object = None) -> Any:
    """Preview a sample without consuming a percentage draw."""
    from waffle.preview import preview_sample as _preview_sample  # noqa: PLC0415

    return _preview_sample(sample_name, changes=changes)


flag_preview_is_active = preview_flag
preview_flag_is_active = preview_flag
preview_switch_is_active = preview_switch
preview_sample_is_active = preview_sample
switch_preview = preview_switch
sample_preview = preview_sample


def preview_flags(request: HttpRequest, flag_names: object = None, changes: object = None) -> Any:
    """Preview several flags independently."""
    from waffle.preview import preview_flags as _preview_flags  # noqa: PLC0415

    return _preview_flags(request, flag_names, changes)


def __getattr__(name: str) -> Any:
    if name in ('PreviewResult', 'PreviewReceipt', 'FlagPreviewResult'):
        from waffle.preview import PreviewResult  # noqa: PLC0415

        return PreviewResult
    raise AttributeError(name)
