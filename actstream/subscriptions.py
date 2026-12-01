"""
Subscription-aware stream reading.

This module implements a read path that explains *why* each action was
included in a user's stream: every action is paired with the set of
subscription sources (follows) that matched it, so an action that matches
several subscriptions is still returned only once.

The follow set used for a query is encoded into an opaque, self-contained
version token. Passing that token back on continuation pages guarantees
that every page is interpreted with the exact same subscription set as the
first page, even if follows were changed in the meantime. The token doubles
as a saved receipt: it can be decoded later to verify which subscriptions
were used. Reading a stream never writes to the database and never emits
new actions.
"""

import base64
import binascii
import json
from typing import NamedTuple, Optional, Sequence

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q

ROLE_ACTOR = 'actor'
ROLE_TARGET = 'target'
ROLE_ACTION_OBJECT = 'action_object'

#: Fixed role ordering used when presenting sources of a single action.
#: The order is deterministic and never depends on database query order.
ROLE_ORDER = (ROLE_ACTOR, ROLE_TARGET, ROLE_ACTION_OBJECT)

_VERSION_FORMAT = 1


class InvalidStreamVersion(ValueError):
    """
    Raised when a stream version token cannot be decoded or is malformed.
    """


class FollowEntry(NamedTuple):
    """
    One subscription of a user to an object, as used by a stream version.
    """
    content_type_id: int
    object_id: str
    actor_only: bool
    flag: str


class SubscriptionSource(NamedTuple):
    """
    Explains why an action was included in a user's stream.

    ``role`` is one of ``actor``, ``target`` or ``action_object`` and tells
    where the followed object appears on the action. ``content_type_id`` and
    ``object_id`` identify the followed object, so sources stay correct even
    when different models happen to share the same primary key. ``flag`` is
    the follow flag, or ``None`` for the user's own activity included via
    ``with_user_activity``.
    """
    role: str
    content_type_id: int
    object_id: str
    flag: Optional[str]


class StreamVersion(NamedTuple):
    """
    Decoded content of a stream version token: the subscription snapshot.
    """
    with_user_activity: bool
    follow_flag: Optional[str]
    follows: tuple


class SourcedStreamPage(Sequence):
    """
    One page of a subscription-aware stream.

    ``version`` is the token to pass back to fetch consistent continuation
    pages. ``actions`` is the list of ``Action`` objects, each carrying a
    ``subscription_sources`` tuple of :class:`SubscriptionSource`.
    """

    def __init__(self, version, actions):
        self.version = version
        self.actions = list(actions)

    def __len__(self):
        return len(self.actions)

    def __getitem__(self, index):
        return self.actions[index]

    def __iter__(self):
        return iter(self.actions)

    def __repr__(self):
        return '<SourcedStreamPage version=%r actions=%r>' % (
            self.version, self.actions)


def _entry_sort_key(entry):
    return (entry.content_type_id, entry.object_id, entry.flag,
            entry.actor_only)


def _source_sort_key(source):
    return (ROLE_ORDER.index(source.role), source.content_type_id,
            source.object_id, source.flag or '')


def snapshot_follows(user, follow_flag=None):
    """
    Returns the user's current follow set as a canonically ordered tuple of
    :class:`FollowEntry`, honoring the same flag filtering as the user
    stream. Only reads the database.
    """
    follows = apps.get_model('actstream', 'follow').objects.filter(user=user)
    if follow_flag:
        follows = follows.filter(flag=follow_flag)
    entries = {
        FollowEntry(
            content_type_id=follow.content_type_id,
            object_id=str(follow.object_id),
            actor_only=bool(follow.actor_only),
            flag=follow.flag,
        )
        for follow in follows
    }
    return tuple(sorted(entries, key=_entry_sort_key))


def encode_version(follows, with_user_activity=False, follow_flag=None):
    """
    Encodes a follow snapshot and its query parameters into an opaque,
    self-contained version token.
    """
    payload = [
        _VERSION_FORMAT,
        bool(with_user_activity),
        follow_flag or None,
        [
            [entry.content_type_id, entry.object_id, entry.actor_only,
             entry.flag]
            for entry in sorted(follows, key=_entry_sort_key)
        ],
    ]
    raw = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    return base64.urlsafe_b64encode(raw).decode('ascii')


def decode_version(token):
    """
    Decodes a version token back into a :class:`StreamVersion`, so a saved
    receipt can be used to verify which subscriptions produced old hits.
    Raises :class:`InvalidStreamVersion` for malformed tokens.
    """
    try:
        raw = base64.urlsafe_b64decode(token.encode('ascii'))
        payload = json.loads(raw.decode('utf-8'))
        version, with_user_activity, follow_flag, follows = payload
        if version != _VERSION_FORMAT:
            raise ValueError('unsupported version format %r' % (version,))
        entries = tuple(sorted((
            FollowEntry(
                content_type_id=int(content_type_id),
                object_id=str(object_id),
                actor_only=bool(actor_only),
                flag=str(flag),
            )
            for content_type_id, object_id, actor_only, flag in follows
        ), key=_entry_sort_key))
    except (TypeError, ValueError, KeyError, binascii.Error,
            UnicodeDecodeError) as exc:
        raise InvalidStreamVersion(
            'invalid stream version token') from exc
    return StreamVersion(
        with_user_activity=bool(with_user_activity),
        follow_flag=follow_flag,
        follows=entries,
    )


def follows_to_q(follows, with_user_activity=False, user=None):
    """
    Builds the action filter for a follow snapshot, mirroring the semantics
    of ``ActionManager.user``: actor hits always match, target and
    action_object hits only for follows that are not ``actor_only``.
    """
    q = Q()
    if with_user_activity and user is not None:
        q |= Q(
            actor_content_type=ContentType.objects.get_for_model(user),
            actor_object_id=user.pk,
        )
    by_content_type = {}
    for entry in follows:
        by_content_type.setdefault(entry.content_type_id, []).append(entry)
    for content_type_id, entries in by_content_type.items():
        object_ids = [entry.object_id for entry in entries]
        q |= Q(
            actor_content_type_id=content_type_id,
            actor_object_id__in=object_ids,
        )
        wide_object_ids = [
            entry.object_id for entry in entries if not entry.actor_only
        ]
        if wide_object_ids:
            q |= Q(
                target_content_type_id=content_type_id,
                target_object_id__in=wide_object_ids,
            ) | Q(
                action_object_content_type_id=content_type_id,
                action_object_object_id__in=wide_object_ids,
            )
    return q


def attribute_sources(action, follows, with_user_activity=False,
                      user_content_type_id=None, user_object_id=None):
    """
    Computes the subscription sources of a single action against a follow
    snapshot. Returns a deterministically ordered tuple of
    :class:`SubscriptionSource`; objects that are not followed never appear.
    """
    sources = set()
    if (with_user_activity and user_content_type_id is not None
            and action.actor_content_type_id == user_content_type_id
            and str(action.actor_object_id) == str(user_object_id)):
        sources.add(SubscriptionSource(
            role=ROLE_ACTOR,
            content_type_id=user_content_type_id,
            object_id=str(user_object_id),
            flag=None,
        ))
    for entry in follows:
        if (action.actor_content_type_id == entry.content_type_id
                and str(action.actor_object_id) == entry.object_id):
            sources.add(SubscriptionSource(
                role=ROLE_ACTOR,
                content_type_id=entry.content_type_id,
                object_id=entry.object_id,
                flag=entry.flag,
            ))
        if entry.actor_only:
            continue
        if (action.target_content_type_id is not None
                and action.target_content_type_id == entry.content_type_id
                and str(action.target_object_id) == entry.object_id):
            sources.add(SubscriptionSource(
                role=ROLE_TARGET,
                content_type_id=entry.content_type_id,
                object_id=entry.object_id,
                flag=entry.flag,
            ))
        if (action.action_object_content_type_id is not None
                and action.action_object_content_type_id
                == entry.content_type_id
                and str(action.action_object_object_id) == entry.object_id):
            sources.add(SubscriptionSource(
                role=ROLE_ACTION_OBJECT,
                content_type_id=entry.content_type_id,
                object_id=entry.object_id,
                flag=entry.flag,
            ))
    return tuple(sorted(sources, key=_source_sort_key))
