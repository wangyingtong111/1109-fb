"""Region-aware postal code decisions for addresses edited over time.

An address does not only contain a postal code.  It also contains the region
that was selected when the value was entered, the version of the rule that
accepted it, and the literal value the user supplied.  All three need to be
kept together, otherwise a later default or a later rule change can silently
rewrite a value that was already valid.

The classes here deliberately do not depend on a database model.  Applications
can persist :meth:`PostalDecision.as_dict` and
:meth:`AddressRecord.as_dict` in their own tables, while form code can use
:class:`RegionalPostalCodeField` alongside the existing country-specific
fields.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping
from uuid import uuid4

from django import forms
from django.core.exceptions import ValidationError

VALID = 'valid'
EMPTY = 'empty'
MISMATCH = 'mismatch'
REVIEW = 'review'

_REGION_KEYS = ('region', 'country', 'country_code')
_POSTAL_KEYS = ('postal_code', 'postcode', 'postal', 'zip', 'zip_code')
_POINT_ALIASES = {
    'to': 'recipient',
    'ship_to': 'recipient',
    'from': 'sender',
    'ship_from': 'sender',
}


def normalize_region(region):
    """Return the canonical representation used for rule lookup."""
    if region is None:
        return None
    value = str(region).strip().upper()
    return value or None


def _canonical_point(point):
    if point is None:
        return None
    value = str(point).strip().lower()
    return _POINT_ALIASES.get(value, value)


def _field_normalizer(field_class):
    def normalize(value):
        field = field_class(required=False)
        cleaned = field.clean(value)
        return '' if cleaned in field.empty_values else cleaned

    return normalize


@dataclass(frozen=True)
class PostalRule:
    """One concrete postal-code rule version for a region."""

    region: str
    version: str
    normalizer: Callable[[Any], str]
    description: str = ''

    def __post_init__(self):
        object.__setattr__(self, 'region', normalize_region(self.region) or '')
        object.__setattr__(self, 'version', str(self.version))

    @property
    def label(self):
        return self.description or f'{self.region} postal code rule {self.version}'

    def normalize(self, value):
        return self.normalizer(value)


class PostalRuleSet:
    """A deliberately explicit registry of region and rule-version pairs.

    ``resolve()`` never falls back to another region.  An unknown region, or an
    explicitly requested unknown version, returns ``None`` so callers can put
    the value into a reviewable state.
    """

    def __init__(self, rules=(), defaults=None, default_region=None):
        self._rules = {}
        self._defaults = {}
        self.default_region = normalize_region(default_region)
        for rule in rules:
            self.register(rule)
        for region, version in (defaults or {}).items():
            self.set_default(region, version)

    def register(self, rule):
        key = (rule.region, rule.version)
        self._rules[key] = rule
        return rule

    def set_default(self, region, version=None):
        region = normalize_region(region)
        if version is None:
            versions = [
                rule_version for candidate_region, rule_version in self._rules
                if candidate_region == region
            ]
            if len(versions) != 1:
                raise ValueError(f'Expected one rule version for {region!r}.')
            version = versions[0]
        version = str(version)
        if (region, version) not in self._rules:
            raise ValueError(f'No postal rule registered for {region!r} version {version!r}.')
        self._defaults[region] = version

    def set_default_region(self, region):
        self.default_region = normalize_region(region)

    def resolve(self, region, version=None):
        region = normalize_region(region)
        if not region:
            return None
        if version is None:
            version = self._defaults.get(region)
        if version is None:
            versions = [
                rule_version for candidate_region, rule_version in self._rules
                if candidate_region == region
            ]
            if len(versions) == 1:
                version = versions[0]
        if version is None:
            return None
        return self._rules.get((region, str(version)))

    def versions(self, region):
        region = normalize_region(region)
        return tuple(version for candidate, version in self._rules if candidate == region)


_STANDARD_RULES = None


def default_postal_rules():
    """Return the built-in CA, GB and US rule registry."""
    global _STANDARD_RULES
    if _STANDARD_RULES is None:
        from localflavor.ca.forms import CAPostalCodeField
        from localflavor.gb.forms import GBPostcodeField
        from localflavor.us.forms import USZipCodeField

        _STANDARD_RULES = PostalRuleSet(
            [
                PostalRule('CA', 'ca-1', _field_normalizer(CAPostalCodeField),
                           'Canadian postal code (A1A 1A1).'),
                PostalRule('GB', 'gb-1', _field_normalizer(GBPostcodeField),
                           'British postcode.'),
                PostalRule('US', 'us-1', _field_normalizer(USZipCodeField),
                           'U.S. ZIP code (XXXXX or XXXXX-XXXX).'),
            ],
            defaults={'CA': 'ca-1', 'GB': 'gb-1', 'US': 'us-1'},
        )
    return _STANDARD_RULES


@dataclass(frozen=True)
class PostalDecision:
    """The result of applying one rule version to one literal input."""

    raw_input: str
    region: str | None
    rule_version: str | None
    normalized: str | None
    status: str
    message: str = ''
    description: str = ''
    submission_id: str = ''
    reused_from: str | None = None
    explicit_region_change: bool = False

    @property
    def raw(self):
        return self.raw_input

    @property
    def value(self):
        return self.normalized

    @property
    def original_input(self):
        return self.raw_input

    @property
    def normalized_value(self):
        return self.normalized

    @property
    def is_valid(self):
        return self.status == VALID

    @property
    def is_empty(self):
        return self.status == EMPTY

    @property
    def is_mismatch(self):
        return self.status == MISMATCH

    @property
    def needs_review(self):
        return self.status == REVIEW

    def as_dict(self):
        return {
            'raw_input': self.raw_input,
            'region': self.region,
            'rule_version': self.rule_version,
            'normalized': self.normalized,
            'status': self.status,
            'message': self.message,
            'description': self.description,
            'submission_id': self.submission_id,
            'reused_from': self.reused_from,
            'explicit_region_change': self.explicit_region_change,
        }

    to_dict = as_dict


def evaluate_postal_code(region, raw_input, rules=None, version=None, *,
                         submission_id=None, previous=None, explicit_region_change=False):
    """Apply the selected region rule to ``raw_input``.

    ``previous`` is the decision already accepted for the address.  When the
    input is business-equivalent under the same region, the earlier decision is
    returned unchanged, including its original literal value and rule version.
    """
    rules = rules or default_postal_rules()
    region = normalize_region(region)
    submission_id = submission_id or (previous.submission_id if previous else uuid4().hex)
    raw_text = '' if raw_input is None else str(raw_input)

    if not region:
        return PostalDecision(
            raw_input=raw_text, region=None, rule_version=None, normalized=None,
            status=REVIEW, message='Choose a postal-code region before validating the value.',
            submission_id=submission_id,
            reused_from=previous.submission_id if previous else None,
            explicit_region_change=explicit_region_change,
        )

    rule = rules.resolve(region, version)
    if rule is None:
        return PostalDecision(
            raw_input=raw_text, region=region, rule_version=None, normalized=None,
            status=REVIEW,
            message=f'No postal-code rule is registered for region {region}.',
            submission_id=submission_id,
            reused_from=previous.submission_id if previous else None,
            explicit_region_change=explicit_region_change,
        )

    if not raw_text.strip():
        return PostalDecision(
            raw_input=raw_text, region=region, rule_version=rule.version, normalized='',
            status=EMPTY, description=rule.label, submission_id=submission_id,
            reused_from=previous.submission_id if previous else None,
            explicit_region_change=explicit_region_change,
        )

    try:
        normalized = rule.normalize(raw_text)
    except ValidationError as error:
        return PostalDecision(
            raw_input=raw_text, region=region, rule_version=rule.version, normalized=None,
            status=MISMATCH, message=' '.join(str(message) for message in error.messages),
            description=rule.label, submission_id=submission_id,
            reused_from=previous.submission_id if previous else None,
            explicit_region_change=explicit_region_change,
        )

    normalized = normalized or ''
    if (previous is not None and previous.is_valid and previous.region == region
            and previous.normalized == normalized):
        return previous

    return PostalDecision(
        raw_input=raw_text, region=region, rule_version=rule.version, normalized=normalized,
        status=VALID, description=rule.label, submission_id=submission_id,
        reused_from=previous.submission_id if previous else None,
        explicit_region_change=explicit_region_change,
    )


def normalize_postal_code(region, value, rules=None, version=None):
    """Return a normalised value or raise ``ValidationError``.

    This is the compact entry point for callers that do not need to persist the
    rule version.  Use :func:`evaluate_postal_code` when the decision itself
    needs to be stored.
    """
    decision = evaluate_postal_code(region, value, rules, version)
    if decision.is_empty:
        return decision.normalized
    if not decision.is_valid:
        raise ValidationError(decision.message or 'Enter a valid postal code.', code='invalid')
    return decision.normalized


@dataclass(frozen=True)
class AddressRecord:
    """A mailing point with its accepted postal decision and other details."""

    point: str
    region: str | None
    postal: PostalDecision
    details: Mapping[str, Any] = field(default_factory=dict)
    address_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, 'point', _canonical_point(self.point) or 'recipient')
        object.__setattr__(self, 'region', normalize_region(self.region) or self.postal.region)
        object.__setattr__(self, 'details', dict(self.details or {}))

    @property
    def postal_code(self):
        return self.postal.normalized

    @property
    def rule_version(self):
        return self.postal.rule_version

    @property
    def description(self):
        return self.postal.description

    def detail(self, name, default=None):
        return self.details.get(name, default)

    def as_dict(self):
        return {
            'point': self.point,
            'region': self.region,
            'postal': self.postal.as_dict(),
            'details': dict(self.details),
            'address_id': self.address_id,
        }

    to_dict = as_dict


def make_address(point, region, postal_code='', *, rules=None, version=None,
                 details=None, submission_id=None, address_id=None):
    """Build an address record, including a review state for unknown regions."""
    rules = rules or default_postal_rules()
    decision = evaluate_postal_code(
        region, postal_code, rules, version, submission_id=submission_id,
    )
    return AddressRecord(
        point=point, region=region, postal=decision,
        details=details or {}, address_id=address_id,
    )


@dataclass(frozen=True)
class SubmissionResult:
    """Immutable receipt for one attempt to edit an application."""

    committed: bool
    submission_id: str
    before: Mapping[str, Any]
    after: Mapping[str, Any]
    errors: Mapping[str, tuple]
    review: Mapping[str, PostalDecision]
    rule_changes: Mapping[str, bool]
    reused: Mapping[str, Mapping[str, Any]]

    @property
    def ok(self):
        return self.committed

    @property
    def needs_review(self):
        return bool(self.review)

    @property
    def changed_points(self):
        return tuple(point for point, changed in self.rule_changes.items() if changed)

    def rule_changed(self, point):
        return self.rule_changes.get(_canonical_point(point), False)


@dataclass(frozen=True)
class _PointOutcome:
    record: AddressRecord
    error: str | None
    review: PostalDecision | None
    rule_changed: bool
    reused: Mapping[str, Any]


class AddressApplication:
    """An application with independently configured recipient and sender points."""

    def __init__(self, recipient, sender, *, notes='', rules=None,
                 default_region=None, application_id=None):
        if not isinstance(recipient, AddressRecord) or not isinstance(sender, AddressRecord):
            raise TypeError('recipient and sender must be AddressRecord instances.')
        self.rules = rules or default_postal_rules()
        self.default_region = normalize_region(default_region)
        self.application_id = application_id or uuid4().hex
        self._recipient = recipient
        self._sender = sender
        self._notes = notes or ''

    @property
    def recipient(self):
        return self._recipient

    @property
    def sender(self):
        return self._sender

    @property
    def notes(self):
        return self._notes

    def address(self, point):
        point = _canonical_point(point)
        if point == 'recipient':
            return self._recipient
        if point == 'sender':
            return self._sender
        raise KeyError(point)

    def snapshot(self):
        return {
            'application_id': self.application_id,
            'default_region': self.default_region,
            'notes': self._notes,
            'recipient': self._recipient.as_dict(),
            'sender': self._sender.as_dict(),
        }

    @staticmethod
    def _point_changes(changes):
        point_changes = {}
        for point, change in (changes or {}).items():
            canonical = _canonical_point(point)
            if canonical not in ('recipient', 'sender'):
                raise ValueError(f'Unknown address point: {point!r}.')
            point_changes.setdefault(canonical, {}).update(dict(change or {}))
        return point_changes

    @staticmethod
    def _fields(change):
        region_key = next((key for key in _REGION_KEYS if key in change), None)
        postal_key = next((key for key in _POSTAL_KEYS if key in change), None)
        detail_names = tuple(
            key for key in change
            if key not in _REGION_KEYS and key not in _POSTAL_KEYS
        )
        return region_key, postal_key, detail_names

    def _reused_record(self, point, record, detail_names=()):
        details = list(record.details)
        details.extend(name for name in detail_names if name not in details)
        return {
            'reused': True,
            'decision': True,
            'fields': ['region', 'postal_code'],
            'detail_fields': details,
            'rule_version': record.postal.rule_version,
            'submission_id': record.postal.submission_id,
        }

    def _evaluate_point(self, point, existing, change, submission_id):
        if not change:
            return _PointOutcome(
                existing, None, None, False, self._reused_record(point, existing),
            )

        region_key, postal_key, detail_names = self._fields(change)
        new_region = existing.region
        explicit_region_change = False
        if region_key is not None:
            new_region = normalize_region(change[region_key])
            explicit_region_change = new_region != existing.region

        details = dict(existing.details)
        details.update({name: change[name] for name in detail_names})
        postal_touched = postal_key is not None
        if not explicit_region_change and not postal_touched:
            record = AddressRecord(
                point=point, region=existing.region, postal=existing.postal,
                details=details, address_id=existing.address_id,
            )
            return _PointOutcome(
                record, None, None, False,
                self._reused_record(point, existing, detail_names),
            )

        raw_input = change[postal_key] if postal_touched else existing.postal.raw_input
        decision = evaluate_postal_code(
            new_region, raw_input, self.rules,
            submission_id=submission_id,
            previous=existing.postal,
            explicit_region_change=explicit_region_change,
        )
        if decision is existing.postal:
            reused = self._reused_record(point, existing, detail_names)
        else:
            reused = {
                'reused': False,
                'decision': False,
                'fields': (),
                'detail_fields': (),
                'rule_version': decision.rule_version,
                'submission_id': decision.submission_id,
            }
        record = AddressRecord(
            point=point, region=new_region, postal=decision,
            details=details, address_id=existing.address_id,
        )
        return _PointOutcome(
            record,
            decision.message if decision.is_mismatch else None,
            decision if decision.needs_review else None,
            explicit_region_change,
            reused,
        )

    def submit(self, changes=None, *, notes=None, submission_id=None):
        """Validate and commit an edit atomically.

        Only address points present in ``changes`` are evaluated.  A point that
        is not mentioned keeps its decision, including the original region,
        literal input and rule version.  If any changed point fails or needs
        review, neither address nor the notes are written.
        """
        payload = dict(changes or {})
        if notes is None and 'notes' in payload:
            notes = payload.pop('notes')
        point_changes = self._point_changes(payload)
        submission_id = submission_id or uuid4().hex
        before = self.snapshot()
        candidates = {}
        errors = {}
        review = {}
        rule_changes = {}
        reused = {}

        for point, existing in (('recipient', self._recipient), ('sender', self._sender)):
            outcome = self._evaluate_point(
                point, existing, point_changes.get(point), submission_id,
            )
            candidates[point] = outcome.record
            rule_changes[point] = outcome.rule_changed
            reused[point] = outcome.reused
            if outcome.error is not None:
                errors[point] = (outcome.error,)
            elif outcome.review is not None:
                review[point] = outcome.review

        if errors or review:
            return SubmissionResult(
                committed=False, submission_id=submission_id,
                before=before, after=deepcopy(before),
                errors=errors, review=review,
                rule_changes=rule_changes, reused=reused,
            )

        self._recipient = candidates['recipient']
        self._sender = candidates['sender']
        if notes is not None:
            self._notes = notes
        return SubmissionResult(
            committed=True, submission_id=submission_id,
            before=before, after=self.snapshot(),
            errors={}, review={},
            rule_changes=rule_changes, reused=reused,
        )

    def update_notes(self, notes, submission_id=None):
        return self.submit({}, notes=notes, submission_id=submission_id)


@dataclass(frozen=True)
class BatchUpdate:
    application_id: str
    result: SubmissionResult

    @property
    def rule_changed(self):
        return any(self.result.rule_changes.values())

    @property
    def committed(self):
        return self.result.committed


@dataclass(frozen=True)
class BatchUpdateResult:
    updates: tuple[BatchUpdate, ...]

    @property
    def rule_changed_ids(self):
        return tuple(update.application_id for update in self.updates if update.rule_changed)

    @property
    def failed_ids(self):
        return tuple(update.application_id for update in self.updates if not update.committed)


class AddressBook:
    """A small collection of applications for batch note edits."""

    def __init__(self, applications=()):
        self._applications = {}
        for application in applications:
            self.add(application)

    def add(self, application):
        if application.application_id in self._applications:
            raise ValueError(f'Duplicate application id {application.application_id!r}.')
        self._applications[application.application_id] = application
        return application

    def __getitem__(self, application_id):
        return self._applications[application_id]

    def update_notes(self, updates):
        if isinstance(updates, Mapping):
            updates = updates.items()
        results = []
        for update in updates:
            if isinstance(update, Mapping):
                application_id = update.get('application_id') or update.get('id')
                notes = update.get('notes')
                changes = update.get('changes') or {}
                submission_id = update.get('submission_id')
            else:
                application_id, notes = update
                changes = {}
                submission_id = None
            application = self._applications[application_id]
            result = application.submit(
                changes, notes=notes, submission_id=submission_id,
            )
            results.append(BatchUpdate(application_id, result))
        return BatchUpdateResult(tuple(results))


class RegionalPostalCodeField(forms.CharField):
    """A form field that delegates to the rule selected for a region.

    ``clean()`` returns the normalised value as a string.  The full decision,
    including the literal input and the rule version, is available as
    ``last_decision`` after cleaning.
    """

    def __init__(self, region=None, rules=None, version=None, **kwargs):
        self.region = normalize_region(region)
        self.rules = rules or default_postal_rules()
        self.version = version
        self.last_decision = None
        super().__init__(**kwargs)

    def prepare_value(self, value):
        if isinstance(value, PostalDecision):
            return value.raw_input
        return super().prepare_value(value)

    def _raise_for(self, decision):
        self.last_decision = decision
        if decision.needs_review:
            raise ValidationError(decision.message, code='review')
        if decision.is_mismatch:
            raise ValidationError(decision.message, code='invalid')

    def clean(self, value):
        value = super().clean(value)
        if value in self.empty_values:
            self.last_decision = PostalDecision(
                raw_input='' if value is None else str(value),
                region=self.region, rule_version=None, normalized=None,
                status=EMPTY,
            )
            return value
        decision = evaluate_postal_code(
            self.region or self.rules.default_region, value, self.rules, self.version,
        )
        self._raise_for(decision)
        return decision.normalized

    def clean_for_update(self, value, previous=None, region=None, region_changed=False,
                         submission_id=None):
        """Clean a value in the context of an already accepted decision.

        Passing the same region (or a business-equivalent postal value after a
        same-region rule migration) does not count as an explicit region change.
        """
        value = super().clean(value)
        region = normalize_region(region) or self.region
        if previous is not None:
            region = region or previous.region
            if region == previous.region:
                region_changed = False
        if value in self.empty_values:
            self.last_decision = PostalDecision(
                raw_input='' if value is None else str(value),
                region=region, rule_version=previous.rule_version if previous else None,
                normalized='', status=EMPTY,
            )
            return value
        decision = evaluate_postal_code(
            region, value, self.rules, self.version,
            submission_id=submission_id, previous=previous,
            explicit_region_change=region_changed,
        )
        self._raise_for(decision)
        return decision.normalized


PostalCodeField = RegionalPostalCodeField
PostalCodePolicy = PostalRule
PostalCodeRegistry = PostalRuleSet
PostalCodeValue = PostalDecision
PostalAddress = AddressRecord
Shipment = AddressApplication
