from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from unittest import mock

from django.http import HttpRequest

from waffle.utils import get_setting

# Canonical rule identifiers, in the exact order in which a flag is evaluated.
RULE_OVERRIDE = "override"
RULE_EVERYONE = "everyone"
RULE_TESTING = "testing"
RULE_LANGUAGE = "language"
RULE_USER = "user"
RULE_PERCENT = "percent"
RULE_DEFAULT = "default"

RULE_ORDER = (
    RULE_OVERRIDE,
    RULE_EVERYONE,
    RULE_TESTING,
    RULE_LANGUAGE,
    RULE_USER,
    RULE_PERCENT,
    RULE_DEFAULT,
)

# Rule outcomes.
STATUS_DEFAULT = "default"  # the trailing deny / fallback rule settled it
STATUS_MATCHED = "matched"  # evaluated and turned the flag on
STATUS_REJECTED = "rejected"  # evaluated, but did not activate
STATUS_DENIED = "denied"  # evaluated and explicitly opted out
STATUS_NO_PROVIDER = "no_provider"  # nothing backing this rule could decide
STATUS_NOT_RUN = "not_run"  # a sampling rule that was never executed
STATUS_EXISTING_ALLOCATION = "existing_allocation"  # a stored decision was reused
STATUS_SKIPPED = "skipped"  # never evaluated, an earlier rule already won

# Outcomes that count as "checked but did not pass". A sampling rule that was
# never run is still a checked, non-passing rule (unlike a rule that was never
# reached at all because an earlier rule won).
REJECTION_STATUSES = frozenset(
    {STATUS_REJECTED, STATUS_DENIED, STATUS_NO_PROVIDER, STATUS_NOT_RUN}
)

# Outcomes that mark a rule which produced the final answer.
DECIDING_STATUSES = frozenset(
    {STATUS_MATCHED, STATUS_DENIED, STATUS_EXISTING_ALLOCATION, STATUS_DEFAULT}
)


@dataclass
class RuleResult:
    """The outcome of evaluating a single flag rule."""

    rule: str
    status: str
    evaluated: bool = False
    provider_called: bool = False
    value: bool | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def skipped(self) -> bool:
        return self.status == STATUS_SKIPPED

    @property
    def rejected(self) -> bool:
        return self.status in REJECTION_STATUSES

    @property
    def deciding(self) -> bool:
        return self.status in DECIDING_STATUSES

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "status": self.status,
            "evaluated": self.evaluated,
            "provider_called": self.provider_called,
            "value": self.value,
            "detail": dict(self.detail),
        }


@dataclass
class FlagExplanation:
    """Why a flag resolved the way it did for a particular request."""

    flag_name: str
    active: bool | None
    winning_rule: str | None
    rules: list[RuleResult] = field(default_factory=list)
    computed: bool = True
    reused: bool = False

    def result(self, rule: str) -> RuleResult | None:
        for candidate in self.rules:
            if candidate.rule == rule:
                return candidate
        return None

    @property
    def checked_rules(self) -> list[RuleResult]:
        """Every rule that was actually evaluated."""
        return [result for result in self.rules if result.evaluated]

    @property
    def rejected_rules(self) -> list[RuleResult]:
        """Checked rules that did not activate the flag."""
        return [result for result in self.rules if result.rejected]

    @property
    def skipped_rules(self) -> list[RuleResult]:
        """Rules never reached because an earlier rule already decided."""
        return [result for result in self.rules if result.skipped]

    @property
    def providers_called(self) -> list[str]:
        """Names of the rules whose backing provider was consulted."""
        return [result.rule for result in self.rules if result.provider_called]

    @property
    def provider_call_count(self) -> int:
        return len(self.providers_called)

    @property
    def has_existing_allocation(self) -> bool:
        """True when a previously stored decision settled the flag."""
        return any(result.status == STATUS_EXISTING_ALLOCATION for result in self.rules)

    def to_dict(self) -> dict[str, Any]:
        return {
            "flag_name": self.flag_name,
            "active": self.active,
            "winning_rule": self.winning_rule,
            "computed": self.computed,
            "reused": self.reused,
            "rules": [result.to_dict() for result in self.rules],
        }

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def __getitem__(self, key: str) -> Any:
        if key == "rules":
            return [result.to_dict() for result in self.rules]
        return getattr(self, key)


def _skipped(rule: str) -> RuleResult:
    return RuleResult(rule=rule, status=STATUS_SKIPPED, evaluated=False)


def _decided(rule: str, value: bool, detail: dict[str, Any]) -> RuleResult:
    return RuleResult(
        rule=rule,
        status=STATUS_MATCHED if value else STATUS_DENIED,
        evaluated=True,
        provider_called=True,
        value=value,
        detail=detail,
    )


def explain_flag(flag: Any, request: HttpRequest) -> FlagExplanation:
    """Build a read-only explanation of ``flag`` for ``request``.

    The evaluation order mirrors :meth:`Flag.is_active`, but this never mutates
    the request: no rollout markers are written and no random sampling draw is
    performed. Only data already present on the request/cookies is consulted.
    """
    results: list[RuleResult] = []

    def finalize(active: bool | None, winning_rule: str) -> FlagExplanation:
        seen = {result.rule for result in results}
        for rule in RULE_ORDER:
            if rule not in seen:
                results.append(_skipped(rule))
        return FlagExplanation(
            flag_name=flag.name,
            active=active,
            winning_rule=winning_rule,
            rules=results,
        )

    # A flag that does not exist falls back to the configured default, without
    # creating a database row as a side effect.
    if not flag.pk:
        default_value = get_setting("FLAG_DEFAULT")
        results.append(
            RuleResult(
                rule=RULE_DEFAULT,
                status=STATUS_DEFAULT,
                evaluated=True,
                value=default_value,
                detail={"reason": "flag_not_found"},
            )
        )
        return finalize(default_value, RULE_DEFAULT)

    # 1. Explicit query-string override.
    if get_setting("OVERRIDE") and flag.name in request.GET:
        value = request.GET[flag.name] == "1"
        results.append(_decided(RULE_OVERRIDE, value, {"source": "querystring"}))
        return finalize(value, RULE_OVERRIDE)
    results.append(
        RuleResult(
            rule=RULE_OVERRIDE,
            status=STATUS_NO_PROVIDER,
            evaluated=True,
            detail={"enabled": bool(get_setting("OVERRIDE"))},
        )
    )

    # 2. Everyone / global kill switch.
    if flag.everyone is True:
        results.append(_decided(RULE_EVERYONE, True, {"source": "everyone"}))
        return finalize(True, RULE_EVERYONE)
    if flag.everyone is False:
        results.append(_decided(RULE_EVERYONE, False, {"source": "everyone"}))
        return finalize(False, RULE_EVERYONE)
    results.append(RuleResult(rule=RULE_EVERYONE, status=STATUS_NO_PROVIDER, evaluated=True))

    # 3. Testing mode (query string, header, then cookie).
    testing_result = _explain_testing(flag, request)
    results.append(testing_result)
    if testing_result.deciding:
        return finalize(testing_result.value, RULE_TESTING)

    # 4. Language.
    language_result = _explain_language(flag, request)
    results.append(language_result)
    if language_result.status == STATUS_MATCHED:
        return finalize(True, RULE_LANGUAGE)

    # 5. User / group.
    user_result = _explain_user(flag, request)
    results.append(user_result)
    if user_result.status == STATUS_MATCHED:
        return finalize(True, RULE_USER)

    # 6. Percent rollout.
    percent_result = _explain_percent(flag, request)
    results.append(percent_result)
    if percent_result.deciding:
        return finalize(percent_result.value, RULE_PERCENT)

    # 7. Default deny.
    results.append(
        RuleResult(
            rule=RULE_DEFAULT,
            status=STATUS_DEFAULT,
            evaluated=True,
            value=False,
            detail={"reason": "no_rule_matched"},
        )
    )
    return finalize(False, RULE_DEFAULT)


def _explain_testing(flag: Any, request: HttpRequest) -> RuleResult:
    if not flag.testing:
        return RuleResult(rule=RULE_TESTING, status=STATUS_NO_PROVIDER, evaluated=True)

    test_cookie = get_setting("TEST_COOKIE") % flag.name
    test_header = test_cookie.replace("_", "-")

    if test_cookie in request.GET:
        value = request.GET[test_cookie] == "1"
        return _decided(RULE_TESTING, value, {"source": "querystring"})
    if test_header in request.headers:
        value = request.headers[test_header] == "1"
        return _decided(RULE_TESTING, value, {"source": "header"})
    if test_cookie in request.COOKIES:
        value = request.COOKIES[test_cookie] == "True"
        return _decided(RULE_TESTING, value, {"source": "cookie"})
    return RuleResult(rule=RULE_TESTING, status=STATUS_NO_PROVIDER, evaluated=True)


def _explain_language(flag: Any, request: HttpRequest) -> RuleResult:
    configured = [code.strip() for code in flag.languages.split(",")] if flag.languages else []
    if not configured:
        return RuleResult(rule=RULE_LANGUAGE, status=STATUS_NO_PROVIDER, evaluated=True)

    language_code = getattr(request, "LANGUAGE_CODE", None)
    matched = language_code in configured
    return RuleResult(
        rule=RULE_LANGUAGE,
        status=STATUS_MATCHED if matched else STATUS_REJECTED,
        evaluated=True,
        provider_called=True,
        value=True if matched else None,
        detail={"configured": configured, "request_language": language_code},
    )


def _explain_user(flag: Any, request: HttpRequest) -> RuleResult:
    user = getattr(request, "user", None)
    checks: list[str] = []
    provider_calls: list[str] = []

    if flag.authenticated:
        checks.append("authenticated")
        if user is not None and getattr(user, "is_authenticated", False):
            return _user_matched(checks, provider_called=False)
    if flag.staff:
        checks.append("staff")
        if getattr(user, "is_staff", False):
            return _user_matched(checks, provider_called=False)
    if flag.superusers:
        checks.append("superusers")
        if getattr(user, "is_superuser", False):
            return _user_matched(checks, provider_called=False)

    get_user_ids = getattr(flag, "_get_user_ids", None)
    get_group_ids = getattr(flag, "_get_group_ids", None)

    # Trace the public hook so pluggable flag models (which may add their own
    # providers, e.g. a per-company rule) are explained faithfully and each
    # backing provider is only counted once. The wrappers record the call but
    # still return the real data the model needs for its membership checks.
    patches = []
    if callable(get_user_ids):
        original_user_ids = get_user_ids

        def wrap_user_ids() -> Any:
            provider_calls.append("user")
            return original_user_ids()

        patches.append(mock.patch.object(flag, "_get_user_ids", wrap_user_ids))
    if callable(get_group_ids):
        original_group_ids = get_group_ids

        def wrap_group_ids() -> Any:
            provider_calls.append("group")
            return original_group_ids()

        patches.append(mock.patch.object(flag, "_get_group_ids", wrap_group_ids))

    for patch in patches:
        patch.start()
    try:
        matched_by_model = bool(flag.is_active_for_user(user)) if user is not None else False
    finally:
        for patch in patches:
            patch.stop()

    if matched_by_model:
        if "user" in provider_calls:
            checks.append("user")
        if "group" in provider_calls:
            checks.append("group")
        if not provider_calls:
            checks.append("custom")
        return _user_matched(checks, provider_called=bool(provider_calls))

    has_any_provider = bool(checks) or callable(get_user_ids) or callable(get_group_ids)
    return RuleResult(
        rule=RULE_USER,
        status=STATUS_REJECTED if has_any_provider else STATUS_NO_PROVIDER,
        evaluated=True,
        provider_called=bool(provider_calls),
        detail={"checks": checks},
    )


def _user_matched(checks: list[str], provider_called: bool = True) -> RuleResult:
    return RuleResult(
        rule=RULE_USER,
        status=STATUS_MATCHED,
        evaluated=True,
        provider_called=provider_called,
        value=True,
        detail={"checks": checks},
    )


def _explain_percent(flag: Any, request: HttpRequest) -> RuleResult:
    percent = flag.percent
    if not percent or percent <= 0:
        return RuleResult(
            rule=RULE_PERCENT,
            status=STATUS_NO_PROVIDER,
            evaluated=True,
            detail={"percent": None},
        )

    # An allocation already computed for this request wins and is not re-rolled.
    if hasattr(request, "waffles") and flag.name in request.waffles:
        stored_value = request.waffles[flag.name][0]
        return RuleResult(
            rule=RULE_PERCENT,
            status=STATUS_EXISTING_ALLOCATION,
            evaluated=True,
            provider_called=True,
            value=stored_value,
            detail={"source": "request", "percent": str(percent)},
        )

    cookie_name = get_setting("COOKIE") % flag.name
    if cookie_name in request.COOKIES:
        stored_value = request.COOKIES[cookie_name] == "True"
        return RuleResult(
            rule=RULE_PERCENT,
            status=STATUS_EXISTING_ALLOCATION,
            evaluated=True,
            provider_called=True,
            value=stored_value,
            detail={"source": "cookie", "percent": str(percent)},
        )

    # No stored decision: the random draw is not performed for an explanation.
    return RuleResult(
        rule=RULE_PERCENT,
        status=STATUS_NOT_RUN,
        evaluated=True,
        provider_called=False,
        detail={"percent": str(Decimal(str(percent)))},
    )
