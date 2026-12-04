from __future__ import annotations

import hashlib
import logging
import random
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, TypeVar

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, Group
from django.core.exceptions import ValidationError
from django.db import models, router, transaction
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from waffle import (
    get_waffle_sample_model,
    get_waffle_switch_model,
    get_waffle_flag_model,
    managers,
)
from waffle.utils import get_setting, keyfmt, get_cache

logger = logging.getLogger('waffle')

CACHE_EMPTY = '-'


_BaseModelType = TypeVar("_BaseModelType", bound="BaseModel")


class BaseModel(models.Model):
    SINGLE_CACHE_KEY = ''
    ALL_CACHE_KEY = ''

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return self.name

    def natural_key(self) -> tuple[str]:
        return (self.name,)

    @classmethod
    def _cache_key(cls, name: str) -> str:
        return keyfmt(get_setting(cls.SINGLE_CACHE_KEY), name)

    @classmethod
    def get(cls: type[_BaseModelType], name: str) -> _BaseModelType:
        cache = get_cache()
        cache_key = cls._cache_key(name)
        cached = cache.get(cache_key)
        if cached == CACHE_EMPTY:
            return cls(name=name)
        if cached:
            return cached

        try:
            obj = cls.get_from_db(name)
        except cls.DoesNotExist:
            cache.add(cache_key, CACHE_EMPTY)
            return cls(name=name)

        cache.add(cache_key, obj)
        return obj

    @classmethod
    def get_from_db(cls: type[_BaseModelType], name: str) -> _BaseModelType:
        objects = cls.objects
        if get_setting('READ_FROM_WRITE_DB'):
            objects = objects.using(router.db_for_write(cls))
        return objects.get(name=name)

    @classmethod
    def get_all(cls: type[_BaseModelType]) -> list[_BaseModelType]:
        cache = get_cache()
        cache_key = get_setting(cls.ALL_CACHE_KEY)
        cached = cache.get(cache_key)
        if cached == CACHE_EMPTY:
            return []
        if cached:
            return cached

        objs = cls.get_all_from_db()
        if not objs:
            cache.add(cache_key, CACHE_EMPTY)
            return []

        cache.add(cache_key, objs)
        return objs

    @classmethod
    def get_all_from_db(cls: type[_BaseModelType]) -> list[_BaseModelType]:
        objects = cls.objects
        if get_setting('READ_FROM_WRITE_DB'):
            objects = objects.using(router.db_for_write(cls))
        return list(objects.all())

    def flush(self) -> None:
        cache = get_cache()
        keys = [
            self._cache_key(self.name),
            get_setting(self.ALL_CACHE_KEY),
        ]
        cache.delete_many(keys)

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.modified = timezone.now()
        ret = super().save(*args, **kwargs)
        if hasattr(transaction, 'on_commit'):
            transaction.on_commit(self.flush)
        else:
            self.flush()
        return ret

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        ret = super().delete(*args, **kwargs)
        if hasattr(transaction, 'on_commit'):
            transaction.on_commit(self.flush)
        else:
            self.flush()
        return ret


def set_flag(request: HttpRequest, flag_name: str, active: bool | None = True, session_only: bool = False) -> None:
    """Set a flag value on a request object."""
    if not hasattr(request, 'waffles'):
        request.waffles = {}
    request.waffles[flag_name] = [active, session_only]


class AbstractBaseFlag(BaseModel):
    """A feature flag.

    Flags are active (or not) on a per-request basis.

    """
    name = models.CharField(
        max_length=100,
        unique=True,
        help_text=_('The human/computer readable name.'),
        verbose_name=_('Name'),
    )
    everyone = models.BooleanField(
        blank=True,
        null=True,
        help_text=_(
            'Flip this flag on (Yes) or off (No) for everyone, overriding all '
            'other settings. Leave as Unknown to use normally.'),
        verbose_name=_('Everyone'),
    )
    percent = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        help_text=_('A number between 0.0 and 99.9 to indicate a percentage of '
                    'users for whom this flag will be active.'),
        verbose_name=_('Percent'),
    )
    testing = models.BooleanField(
        default=False,
        help_text=_('Allow this flag to be set for a session for user testing'),
        verbose_name=_('Testing'),
    )
    superusers = models.BooleanField(
        default=True,
        help_text=_('Flag always active for superusers?'),
        verbose_name=_('Superusers'),
    )
    staff = models.BooleanField(
        default=False,
        help_text=_('Flag always active for staff?'),
        verbose_name=_('Staff'),
    )
    authenticated = models.BooleanField(
        default=False,
        help_text=_('Flag always active for authenticated users?'),
        verbose_name=_('Authenticated'),
    )
    languages = models.TextField(
        blank=True,
        default='',
        help_text=_('Activate this flag for users with one of these languages (comma-separated list)'),
        verbose_name=_('Languages'),
    )
    rollout = models.BooleanField(
        default=False,
        help_text=_('Activate roll-out mode?'),
        verbose_name=_('Rollout'),
    )
    note = models.TextField(
        blank=True,
        help_text=_('Note where this Flag is used.'),
        verbose_name=_('Note'),
    )
    created = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        help_text=_('Date when this Flag was created.'),
        verbose_name=_('Created'),
    )
    modified = models.DateTimeField(
        default=timezone.now,
        help_text=_('Date when this Flag was last modified.'),
        verbose_name=_('Modified'),
    )

    objects = managers.FlagManager()

    SINGLE_CACHE_KEY = 'FLAG_CACHE_KEY'
    ALL_CACHE_KEY = 'ALL_FLAGS_CACHE_KEY'

    class Meta:
        abstract = True
        verbose_name = _('Flag')
        verbose_name_plural = _('Flags')

    def flush(self) -> None:
        cache = get_cache()
        keys = self.get_flush_keys()
        cache.delete_many(keys)

    def get_flush_keys(self, flush_keys: list[str] | None = None) -> list[str]:
        flush_keys = flush_keys or []
        flush_keys.extend([
            self._cache_key(self.name),
            get_setting('ALL_FLAGS_CACHE_KEY'),
        ])
        return flush_keys

    def is_active_for_user(self, user: AbstractBaseUser) -> bool | None:
        # According to the docs, everyone should override all the other settings
        if self.everyone is not None:
            return self.everyone

        if self.authenticated and user.is_authenticated:
            return True

        if self.staff and getattr(user, 'is_staff', False):
            return True

        if self.superusers and getattr(user, 'is_superuser', False):
            return True

        return None

    def _is_active_for_user(self, request: HttpRequest) -> bool | None:
        user = getattr(request, "user", None)
        if user:
            return self.is_active_for_user(user)
        return False

    def _is_active_for_language(self, request: HttpRequest) -> bool | None:
        if self.languages:
            languages = [ln.strip() for ln in self.languages.split(',')]
            if (hasattr(request, 'LANGUAGE_CODE')
                    and request.LANGUAGE_CODE in languages):
                return True
        return None

    def _is_active_for_percent(self, request: HttpRequest, read_only: bool) -> bool | None:
        if self.percent and self.percent > 0:
            if not hasattr(request, 'waffles'):
                request.waffles = {}
            elif self.name in request.waffles:
                return request.waffles[self.name][0]

            cookie = get_setting('COOKIE') % self.name
            if cookie in request.COOKIES:
                flag_active = request.COOKIES[cookie] == 'True'
                if not read_only:
                    set_flag(request, self.name, flag_active, self.rollout)
                return flag_active

            if not read_only:
                if Decimal(str(random.uniform(0, 100))) <= self.percent:
                    set_flag(request, self.name, True, self.rollout)
                    return True
                set_flag(request, self.name, False, self.rollout)

        return None

    def is_active(self, request: HttpRequest, read_only: bool = False) -> bool | None:
        experiment_name = get_experiment_name_for_flag(self.name)
        if experiment_name is not None:
            receipt = resolve_experiment(request, experiment_name)
            return receipt.variant == self.name

        if not self.pk:
            log_level = get_setting('LOG_MISSING_FLAGS')
            if log_level:
                logger.log(log_level, 'Flag %s not found', self.name)
            if get_setting('CREATE_MISSING_FLAGS'):
                flag, _created = get_waffle_flag_model().objects.get_or_create(
                    name=self.name,
                    defaults={
                        'everyone': get_setting('FLAG_DEFAULT')
                    }
                )
                cache = get_cache()
                cache.set(self._cache_key(self.name), flag)

            return get_setting('FLAG_DEFAULT')

        if get_setting('OVERRIDE'):
            if self.name in request.GET:
                return request.GET[self.name] == '1'

        if self.everyone:
            return True
        elif self.everyone is False:
            return False

        if self.testing:  # Testing mode is on.
            tc = get_setting('TEST_COOKIE') % self.name
            th = tc.replace('_', '-')
            on = None
            if tc in request.GET:
                on = request.GET[tc] == '1'
            elif th in request.headers:
                on = request.headers[th] == '1'
            if on is not None:
                if not hasattr(request, 'waffle_tests'):
                    request.waffle_tests = {}
                request.waffle_tests[self.name] = on
                return on
            if tc in request.COOKIES:
                return request.COOKIES[tc] == 'True'

        active_for_language = self._is_active_for_language(request)
        if active_for_language is not None:
            return active_for_language

        active_for_user = self._is_active_for_user(request)
        if active_for_user is not None:
            return active_for_user

        active_for_percent = self._is_active_for_percent(request, read_only)
        if active_for_percent is not None:
            return active_for_percent

        return False


class AbstractUserFlag(AbstractBaseFlag):
    groups = models.ManyToManyField(
        Group,
        blank=True,
        help_text=_('Activate this flag for these user groups.'),
        verbose_name=_('Groups'),
    )
    users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        help_text=_('Activate this flag for these users.'),
        verbose_name=_('Users'),
    )

    _prefetched_user_ids: set | None = None
    _prefetched_group_ids: set | None = None

    class Meta(AbstractBaseFlag.Meta):
        abstract = True
        verbose_name = _('Flag')
        verbose_name_plural = _('Flags')

    def get_flush_keys(self, flush_keys: list[str] | None = None) -> list[str]:
        flush_keys = super().get_flush_keys(flush_keys)
        flush_keys.extend([
            keyfmt(get_setting('FLAG_USERS_CACHE_KEY'), self.name),
            keyfmt(get_setting('FLAG_GROUPS_CACHE_KEY'), self.name),
        ])
        return flush_keys

    @classmethod
    def get_all(cls):
        flags = super().get_all()
        prefetched = cls._prefetch_user_group_ids(flags)
        for flag in flags:
            for attr, val in prefetched.get(flag.name, {}).items():
                setattr(flag, attr, val)
        return flags

    @classmethod
    def _prefetch_user_group_ids(cls, flags: list) -> dict[str, dict[str, set]]:
        if not flags:
            return {}
        cache = get_cache()
        user_key_fmt = get_setting('FLAG_USERS_CACHE_KEY')
        group_key_fmt = get_setting('FLAG_GROUPS_CACHE_KEY')
        user_keys = [keyfmt(user_key_fmt, f.name) for f in flags]
        group_keys = [keyfmt(group_key_fmt, f.name) for f in flags]
        cached = cache.get_many(user_keys + group_keys)
        result: dict[str, dict[str, set]] = {}
        for keys, attr in [(user_keys, '_prefetched_user_ids'), (group_keys, '_prefetched_group_ids')]:
            for flag, key in zip(flags, keys):
                if key in cached:
                    val = cached[key]
                    result.setdefault(flag.name, {})[attr] = set() if val == CACHE_EMPTY else val
        return result

    def _get_user_ids(self) -> set[Any]:
        if self._prefetched_user_ids is not None:
            return self._prefetched_user_ids
        cache = get_cache()
        cache_key = keyfmt(get_setting('FLAG_USERS_CACHE_KEY'), self.name)
        cached = cache.get(cache_key)
        if cached == CACHE_EMPTY:
            return set()
        if cached:
            return cached

        user_ids = set(self.users.all().values_list('pk', flat=True))
        if not user_ids:
            cache.add(cache_key, CACHE_EMPTY)
            return set()

        cache.add(cache_key, user_ids)
        return user_ids

    def _get_group_ids(self) -> set[Any]:
        if self._prefetched_group_ids is not None:
            return self._prefetched_group_ids
        cache = get_cache()
        cache_key = keyfmt(get_setting('FLAG_GROUPS_CACHE_KEY'), self.name)
        cached = cache.get(cache_key)
        if cached == CACHE_EMPTY:
            return set()
        if cached:
            return cached

        group_ids = set(self.groups.all().values_list('pk', flat=True))
        if not group_ids:
            cache.add(cache_key, CACHE_EMPTY)
            return set()

        cache.add(cache_key, group_ids)
        return group_ids

    def is_active_for_user(self, user: AbstractBaseUser) -> bool | None:
        is_active = super().is_active_for_user(user)
        if is_active:
            return is_active

        user_ids = self._get_user_ids()
        if hasattr(user, 'pk') and user.pk in user_ids:
            return True

        if hasattr(user, 'groups'):
            group_ids = self._get_group_ids()
            if group_ids:
                user_groups = set(user.groups.all().values_list('pk', flat=True))
                if group_ids.intersection(user_groups):
                    return True

        return None


class Flag(AbstractUserFlag):
    """A feature flag.

    Flags are active (or not) on a per-request basis.

    """
    class Meta(AbstractUserFlag.Meta):
        swappable = 'WAFFLE_FLAG_MODEL'
        verbose_name = _('Flag')
        verbose_name_plural = _('Flags')


class AbstractBaseSwitch(BaseModel):
    """A feature switch.

    Switches are active, or inactive, globally.

    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text=_('The human/computer readable name.'),
        verbose_name=_('Name'),
    )
    active = models.BooleanField(
        default=False,
        help_text=_('Is this switch active?'),
        verbose_name=_('Active'),
    )
    note = models.TextField(
        blank=True,
        help_text=_('Note where this Switch is used.'),
        verbose_name=_('Note'),
    )
    created = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        help_text=_('Date when this Switch was created.'),
        verbose_name=_('Created'),
    )
    modified = models.DateTimeField(
        default=timezone.now,
        help_text=_('Date when this Switch was last modified.'),
        verbose_name=_('Modified'),
    )

    objects = managers.SwitchManager()

    SINGLE_CACHE_KEY = 'SWITCH_CACHE_KEY'
    ALL_CACHE_KEY = 'ALL_SWITCHES_CACHE_KEY'

    class Meta:
        abstract = True
        verbose_name = _('Switch')
        verbose_name_plural = _('Switches')

    def is_active(self) -> bool:
        if not self.pk:
            log_level = get_setting('LOG_MISSING_SWITCHES')
            if log_level:
                logger.log(log_level, 'Switch %s not found', self.name)
            if get_setting('CREATE_MISSING_SWITCHES'):
                switch, _created = get_waffle_switch_model().objects.get_or_create(
                    name=self.name, defaults={"active": get_setting("SWITCH_DEFAULT")}
                )
                cache = get_cache()
                cache.set(self._cache_key(self.name), switch)

            return get_setting('SWITCH_DEFAULT')

        return self.active


class AbstractBaseSample(BaseModel):
    """A sample of users.

    A sample is true some percentage of the time, but is not connected
    to users or requests.

    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text=_('The human/computer readable name.'),
        verbose_name=_('Name'),
    )
    percent = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        help_text=_('A number between 0.0 and 100.0 to indicate a percentage of the time '
                    'this sample will be active.'),
        verbose_name=_('Percent'),
    )
    note = models.TextField(
        blank=True,
        help_text=_('Note where this Sample is used.'),
        verbose_name=_('Note'),
    )
    created = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        help_text=_('Date when this Sample was created.'),
        verbose_name=_('Created'),
    )
    modified = models.DateTimeField(
        default=timezone.now,
        help_text=_('Date when this Sample was last modified.'),
        verbose_name=_('Modified'),
    )

    objects = managers.SampleManager()

    SINGLE_CACHE_KEY = 'SAMPLE_CACHE_KEY'
    ALL_CACHE_KEY = 'ALL_SAMPLES_CACHE_KEY'

    class Meta:
        abstract = True
        verbose_name = _('Sample')
        verbose_name_plural = _('Samples')

    def is_active(self) -> bool:
        if not self.pk:
            log_level = get_setting('LOG_MISSING_SAMPLES')
            if log_level:
                logger.log(log_level, 'Sample %s not found', self.name)
            if get_setting('CREATE_MISSING_SAMPLES'):

                default_percent = 100 if get_setting('SAMPLE_DEFAULT') else 0

                sample, _created = get_waffle_sample_model().objects.get_or_create(
                    name=self.name, defaults={"percent": default_percent}
                )
                cache = get_cache()
                cache.set(self._cache_key(self.name), sample)

            return get_setting('SAMPLE_DEFAULT')
        return Decimal(str(random.uniform(0, 100))) <= self.percent


class Switch(AbstractBaseSwitch):
    """A feature switch.

    Switches are active, or inactive, globally.

    """
    class Meta(AbstractBaseSwitch.Meta):
        swappable = 'WAFFLE_SWITCH_MODEL'
        verbose_name = _('Switch')
        verbose_name_plural = _('Switches')


class Sample(AbstractBaseSample):
    """A sample of users.

    A sample is true some percentage of the time, but is not connected
    to users or requests.

    """
    class Meta(AbstractBaseSample.Meta):
        swappable = 'WAFFLE_SAMPLE_MODEL'
        verbose_name = _('Sample')
        verbose_name_plural = _('Samples')


REASON_ASSIGNED = 'assigned'
REASON_CONTROL = 'control'
REASON_VARIANT_UNAVAILABLE = 'variant_unavailable'
REASON_NO_VALID_CANDIDATE = 'no_valid_candidate'
REASON_MISSING = 'missing'


@dataclass(frozen=True)
class AssignmentReceipt:
    """Record of a single experiment assignment decision.

    Captures the bucket, the chosen variant (or None when no candidate
    was adopted), the reason for the outcome, and a snapshot of the
    ratio configuration that was used, so a decision can be verified
    later even if the configuration changes afterwards.

    """
    experiment: str
    bucket: int | None
    variant: str | None
    reason: str
    variants: tuple[tuple[str, str, str, bool], ...]
    modified: datetime | None

    @property
    def adopted(self) -> bool:
        return self.variant is not None


_bucket_override: int | None = None


def get_experiment_bucket(request: HttpRequest, experiment_name: str) -> int:
    """Return the bucket (0-99) for this request within an experiment.

    The bucket is deterministic per experiment and per identity, so the
    same user keeps their assignment while different experiments bucket
    the same user independently. A fixed bucket can be forced locally
    (without real traffic) by setting ``request.waffle_bucket``.

    """
    override = getattr(request, 'waffle_bucket', None)
    if override is None:
        override = _bucket_override
    if override is not None:
        return int(override) % 100

    identity = None
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        identity = f'user:{user.pk}'
    else:
        session = getattr(request, 'session', None)
        session_key = getattr(session, 'session_key', None)
        if session_key:
            identity = f'session:{session_key}'
    if identity is None:
        return random.randint(0, 99)
    digest = hashlib.md5(f'{experiment_name}:{identity}'.encode('utf-8')).hexdigest()
    return int(digest, 16) % 100


def resolve_experiment(request: HttpRequest, experiment_name: str) -> AssignmentReceipt:
    """Resolve the assignment for an experiment on this request.

    The decision is made at most once per request and experiment; the
    receipt (including the configuration snapshot) is cached on the
    request, so repeated reads and reads of sibling variants always
    observe the same assignment, even if the configuration changes
    mid-request.

    """
    receipts = getattr(request, 'waffle_experiments', None)
    if receipts is None:
        receipts = {}
        request.waffle_experiments = receipts
    if experiment_name not in receipts:
        receipts[experiment_name] = Experiment.get(experiment_name).resolve(request)
    return receipts[experiment_name]


def get_experiment_name_for_flag(flag_name: str) -> str | None:
    """Return the experiment a flag belongs to, or None.

    Flags not participating in the mutual-exclusion protocol are not
    affected by experiment resolution at all.

    """
    cache = get_cache()
    cache_key = get_setting('EXPERIMENT_FLAG_MAP_CACHE_KEY')
    mapping = cache.get(cache_key)
    if mapping is None:
        mapping = dict(
            ExperimentVariant.objects.values_list('flag_name', 'experiment__name')
        )
        cache.add(cache_key, mapping)
    return mapping.get(flag_name)


def validate_experiment_variants(variants: list[ExperimentVariant]) -> None:
    """Validate a set of variants before switching an experiment over.

    Rejects configurations with overlapping ratio intervals or without
    any valid (enabled) candidate, with explicit reasons.

    """
    errors = []
    variants = list(variants)
    if not any(v.enabled for v in variants):
        errors.append(ValidationError(
            _('Experiment has no valid candidate: at least one variant must be enabled.'),
            code='no_valid_candidate',
        ))
    for variant in variants:
        if (variant.range_start < 0 or variant.range_end > 100
                or variant.range_start >= variant.range_end):
            errors.append(ValidationError(
                _('Variant %(flag)s has an invalid range [%(start)s, %(end)s): '
                  'ranges must satisfy 0 <= start < end <= 100.'),
                code='invalid_range',
                params={
                    'flag': variant.flag_name,
                    'start': variant.range_start,
                    'end': variant.range_end,
                },
            ))
    for index, first in enumerate(variants):
        for second in variants[index + 1:]:
            if first.range_start < second.range_end and second.range_start < first.range_end:
                errors.append(ValidationError(
                    _('Variants %(first)s and %(second)s have overlapping ratio '
                      'intervals; each bucket must belong to at most one candidate.'),
                    code='overlapping_ranges',
                    params={'first': first.flag_name, 'second': second.flag_name},
                ))
    if errors:
        raise ValidationError(errors)


class Experiment(BaseModel):
    """A mutually exclusive experiment over a set of flag variants.

    Each variant owns a non-overlapping bucket interval. A request
    falling outside every interval stays in the control group, and a
    request landing on an unavailable variant adopts no candidate;
    those buckets are never transferred to another variant.

    """
    name = models.CharField(
        max_length=100,
        unique=True,
        help_text=_('The human/computer readable name.'),
        verbose_name=_('Name'),
    )
    note = models.TextField(
        blank=True,
        help_text=_('Note where this Experiment is used.'),
        verbose_name=_('Note'),
    )
    created = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        help_text=_('Date when this Experiment was created.'),
        verbose_name=_('Created'),
    )
    modified = models.DateTimeField(
        default=timezone.now,
        help_text=_('Date when this Experiment was last modified.'),
        verbose_name=_('Modified'),
    )

    SINGLE_CACHE_KEY = 'EXPERIMENT_CACHE_KEY'
    ALL_CACHE_KEY = 'ALL_EXPERIMENTS_CACHE_KEY'

    class Meta:
        verbose_name = _('Experiment')
        verbose_name_plural = _('Experiments')

    def get_variants(self) -> list[ExperimentVariant]:
        if not self.pk:
            return []
        cache = get_cache()
        cache_key = keyfmt(get_setting('EXPERIMENT_VARIANTS_CACHE_KEY'), self.name)
        cached = cache.get(cache_key)
        if cached == CACHE_EMPTY:
            return []
        if cached is not None:
            return cached

        variants = list(self.variants.all())
        if not variants:
            cache.add(cache_key, CACHE_EMPTY)
            return []

        cache.add(cache_key, variants)
        return variants

    def clean(self) -> None:
        super().clean()
        if self.pk:
            validate_experiment_variants(list(self.variants.all()))

    def resolve(self, request: HttpRequest) -> AssignmentReceipt:
        variants = self.get_variants()
        snapshot = tuple(
            (v.flag_name, str(v.range_start), str(v.range_end), v.enabled)
            for v in variants
        )
        if not self.pk:
            return AssignmentReceipt(
                experiment=self.name, bucket=None, variant=None,
                reason=REASON_MISSING, variants=snapshot, modified=None,
            )
        bucket = get_experiment_bucket(request, self.name)
        if not any(v.enabled for v in variants):
            return AssignmentReceipt(
                experiment=self.name, bucket=bucket, variant=None,
                reason=REASON_NO_VALID_CANDIDATE, variants=snapshot,
                modified=self.modified,
            )
        owner = next(
            (v for v in variants if v.range_start <= bucket < v.range_end),
            None,
        )
        if owner is None:
            return AssignmentReceipt(
                experiment=self.name, bucket=bucket, variant=None,
                reason=REASON_CONTROL, variants=snapshot,
                modified=self.modified,
            )
        if not owner.enabled:
            return AssignmentReceipt(
                experiment=self.name, bucket=bucket, variant=None,
                reason=REASON_VARIANT_UNAVAILABLE, variants=snapshot,
                modified=self.modified,
            )
        return AssignmentReceipt(
            experiment=self.name, bucket=bucket, variant=owner.flag_name,
            reason=REASON_ASSIGNED, variants=snapshot,
            modified=self.modified,
        )

    def flush(self) -> None:
        cache = get_cache()
        keys = [
            self._cache_key(self.name),
            get_setting(self.ALL_CACHE_KEY),
            keyfmt(get_setting('EXPERIMENT_VARIANTS_CACHE_KEY'), self.name),
            get_setting('EXPERIMENT_FLAG_MAP_CACHE_KEY'),
        ]
        cache.delete_many(keys)


class ExperimentVariant(models.Model):
    """One candidate of an experiment, owning a bucket interval.

    ``flag_name`` references the flag readers ask about; a flag may be
    claimed by at most one experiment so a result is never handed to
    another activity based on query order.

    """
    experiment = models.ForeignKey(
        Experiment,
        related_name='variants',
        on_delete=models.CASCADE,
        verbose_name=_('Experiment'),
    )
    flag_name = models.CharField(
        max_length=100,
        unique=True,
        help_text=_('The flag readers check for this candidate.'),
        verbose_name=_('Flag name'),
    )
    range_start = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        help_text=_('Start (inclusive) of the bucket interval, 0.0-100.0.'),
        verbose_name=_('Range start'),
    )
    range_end = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        help_text=_('End (exclusive) of the bucket interval, 0.0-100.0.'),
        verbose_name=_('Range end'),
    )
    enabled = models.BooleanField(
        default=True,
        help_text=_('Whether this candidate is currently available. '
                    'Buckets of an unavailable candidate adopt nothing.'),
        verbose_name=_('Enabled'),
    )

    class Meta:
        verbose_name = _('Experiment variant')
        verbose_name_plural = _('Experiment variants')

    def __str__(self) -> str:
        return f'{self.experiment_id}: {self.flag_name}'

    def clean(self) -> None:
        super().clean()
        errors = []
        if self.flag_name:
            flag_model = get_waffle_flag_model()
            if not flag_model.objects.filter(name=self.flag_name).exists():
                errors.append(ValidationError({
                    'flag_name': ValidationError(
                        _('Flag %(flag)s does not exist; this dependency has '
                          'been cancelled or was never created.'),
                        code='missing_flag',
                        params={'flag': self.flag_name},
                    ),
                }))
            other = ExperimentVariant.objects.filter(flag_name=self.flag_name)
            if self.pk:
                other = other.exclude(pk=self.pk)
            claimed = other.select_related('experiment').first()
            if claimed is not None:
                errors.append(ValidationError({
                    'flag_name': ValidationError(
                        _('Flag %(flag)s is already claimed by experiment '
                          '%(experiment)s.'),
                        code='flag_claimed',
                        params={
                            'flag': self.flag_name,
                            'experiment': claimed.experiment.name,
                        },
                    ),
                }))
        if errors:
            raise ValidationError(errors)

    def flush(self) -> None:
        cache = get_cache()
        keys = [get_setting('EXPERIMENT_FLAG_MAP_CACHE_KEY')]
        experiment = getattr(self, 'experiment', None)
        if experiment is not None:
            keys.append(keyfmt(get_setting('EXPERIMENT_VARIANTS_CACHE_KEY'),
                               experiment.name))
        cache.delete_many(keys)

    def save(self, *args: Any, **kwargs: Any) -> None:
        ret = super().save(*args, **kwargs)
        if hasattr(transaction, 'on_commit'):
            transaction.on_commit(self.flush)
        else:
            self.flush()
        return ret

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        ret = super().delete(*args, **kwargs)
        if hasattr(transaction, 'on_commit'):
            transaction.on_commit(self.flush)
        else:
            self.flush()
        return ret
