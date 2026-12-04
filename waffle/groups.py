from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

from django.db import transaction

import waffle
from waffle.utils import get_cache, get_setting, keyfmt

_state = threading.local()


class SwitchGroup:
    """A consistent commit and read view over a named set of switches.

    A group links a fixed set of switch names so a business operation can
    publish related changes together and read them back as one reconcilable
    unit. Only the linked switches are pinned; unrelated switches keep
    their normal behavior.

    Reads through a group instance are pinned to the group version selected
    at first use. Once a switch value has been recorded it is never
    refreshed, and switches read after a concurrent commit are served from
    the snapshot of the pinned version, so a single request never observes
    half of a published change.

    Commits are atomic: either every linked switch is updated and a new
    version is published, or none of them are.

    Versions and snapshots are stored in the waffle cache. Use a persistent
    cache backend if pinned reads must survive cache eviction.
    """

    def __init__(self, name: str, switch_names: list[str] | tuple[str, ...]) -> None:
        if not switch_names:
            raise ValueError('A switch group requires at least one switch name.')
        self.name = name
        self.switch_names = tuple(switch_names)
        self._version: int | None = None
        self._values: dict[str, bool] = {}

    def __repr__(self) -> str:
        return f'<SwitchGroup {self.name} switches={self.switch_names}>'

    @classmethod
    def _version_key(cls, name: str) -> str:
        return keyfmt(get_setting('GROUP_VERSION_CACHE_KEY'), name)

    @classmethod
    def _snapshot_key(cls, name: str, version: int) -> str:
        return keyfmt(get_setting('GROUP_SNAPSHOT_CACHE_KEY') % (name, version))

    @classmethod
    def current_version(cls, name: str) -> int:
        cache = get_cache()
        cache_key = cls._version_key(name)
        version = cache.get(cache_key)
        if version is None:
            version = 0
            cache.add(cache_key, version)
        return version

    @property
    def version(self) -> int:
        """The group version this view selected at first use."""
        if self._version is None:
            self._version = self.current_version(self.name)
        return self._version

    def _check_member(self, switch_name: str) -> None:
        if switch_name not in self.switch_names:
            raise ValueError(f'Switch {switch_name!r} is not linked to group {self.name!r}.')

    def _live_values(self) -> dict[str, bool]:
        switch_model = waffle.get_waffle_switch_model()
        return {name: switch_model.get(name).is_active() for name in self.switch_names}

    def is_active(self, switch_name: str) -> bool:
        """Read a linked switch, pinned to this view's selected version."""
        self._check_member(switch_name)
        if switch_name in self._values:
            return self._values[switch_name]

        value = self._read(switch_name)
        self._values[switch_name] = value
        return value

    def _read(self, switch_name: str) -> bool:
        version = self.version
        if version != self.current_version(self.name):
            snapshot = get_cache().get(self._snapshot_key(self.name, version)) or {}
            if switch_name in snapshot:
                return snapshot[switch_name]
        return waffle.get_waffle_switch_model().get(switch_name).is_active()

    def commit(self, values: dict[str, bool]) -> int:
        """Atomically publish new values for linked switches.

        Every switch is updated in a single database transaction. If any
        save fails the transaction is rolled back and no linked switch
        serves the new configuration. Returns the newly published version.
        """
        for switch_name in values:
            self._check_member(switch_name)

        switch_model = waffle.get_waffle_switch_model()
        cache = get_cache()
        version_key = self._version_key(self.name)
        cache.add(version_key, 0)

        outgoing_version = self.current_version(self.name)
        cache.add(self._snapshot_key(self.name, outgoing_version), self._live_values())

        with transaction.atomic():
            for switch_name, active in values.items():
                try:
                    switch = switch_model.get_from_db(switch_name)
                except switch_model.DoesNotExist:
                    switch = switch_model(name=switch_name)
                switch.active = active
                switch.save()

        version = cache.incr(version_key)
        cache.set(self._snapshot_key(self.name, version), self._live_values())
        return version

    def selected(self) -> dict[str, tuple[bool | None, int]]:
        """Map each linked switch name to its recorded value and selected version.

        The value is ``None`` for switches this view has not read yet.
        """
        return {name: (self._values.get(name), self.version) for name in self.switch_names}

    def cancel(self) -> dict[str, tuple[bool | None, int]]:
        """Deactivate this group if active and return the selected view."""
        if get_active_group() is self:
            deactivate_group()
        return self.selected()


def activate_group(group: SwitchGroup) -> SwitchGroup | None:
    """Make ``group`` the active group, returning the previously active one."""
    previous = getattr(_state, 'active_group', None)
    _state.active_group = group
    return previous


def get_active_group() -> SwitchGroup | None:
    return getattr(_state, 'active_group', None)


def deactivate_group() -> SwitchGroup | None:
    """Clear the active group and return it, if any."""
    group = get_active_group()
    _state.active_group = None
    return group


@contextmanager
def use_group(group: SwitchGroup) -> Iterator[SwitchGroup]:
    """Activate ``group`` for the duration of the block."""
    previous = activate_group(group)
    try:
        yield group
    finally:
        deactivate_group()
        if previous is not None:
            activate_group(previous)


def is_active(switch_name: str) -> bool:
    """Read a switch through the active group, if it links the switch.

    Switches not linked to the active group (or read without an active
    group) fall back to a normal waffle read and are not pinned.
    """
    group = get_active_group()
    if group is not None and switch_name in group.switch_names:
        return group.is_active(switch_name)
    return waffle.switch_is_active(switch_name)
