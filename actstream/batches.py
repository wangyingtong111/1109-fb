"""
Business batch summaries for actions.

Batching is explicit rather than temporal. Actions are attached to a batch by a
business ``batch_key``; two requests that happen to share a wall-clock minute
stay in separate batches unless they declare the same key. Every action keeps
its own row and its ordinary streams untouched, the batch only adds a business
reading on top.
"""
from django.apps import apps
from django.db import transaction

from actstream.models import ActionBatch, BatchMembership, BatchReceipt


def get_models():
    return (
        apps.get_model('actstream', 'actionbatch'),
        apps.get_model('actstream', 'batchmembership'),
        apps.get_model('actstream', 'batchreceipt'),
    )


@transaction.atomic
def create_batch(batch_key, actions, cause='', title='',
                 late_policy=ActionBatch.MERGE, public=True,
                 material_numbers=None, created=None):
    """
    Create a batch from ``actions`` and attach them as its original members.

    ``actions`` is an ordered iterable of either :class:`~actstream.models.Action`
    instances or ``(action, role, material_number)`` triples. The provided order
    becomes the deterministic business ordering marker.
    """
    ActionBatch, BatchMembership, _ = get_models()
    batch_kwargs = {
        'batch_key': batch_key,
        'cause': cause,
        'title': title,
        'late_policy': late_policy,
        'public': public,
    }
    if created is not None:
        batch_kwargs['created'] = created
    batch = ActionBatch.objects.create(**batch_kwargs)

    fallback_numbers = material_numbers or []
    for position, item in enumerate(actions):
        action, role, material_number = _unpack_member(item, fallback_numbers)
        BatchMembership.objects.create(
            batch=batch,
            action=action,
            role=role or '',
            business_order=position,
            material_number=material_number or '',
            kind=BatchMembership.ORIGINAL,
            is_late=False,
        )
    return batch


@transaction.atomic
def attach_late_action(batch, action, business_order, role='',
                       material_number='', received=None):
    """
    Attach a late-arriving action to an existing batch.

    The action is never promoted into a new batch. The batch's ``late_policy``
    decides whether it is merged at its real business position or appended as a
    traceable supplement. The original :class:`~actstream.models.Action` keeps
    its own timestamp and remains queryable through every ordinary stream.
    """
    _, BatchMembership, _ = get_models()
    kwargs = {
        'batch': batch,
        'action': action,
        'role': role or '',
        'material_number': material_number or '',
        'is_late': True,
    }
    if received is not None:
        kwargs['received'] = received

    if batch.late_policy == ActionBatch.SUPPLEMENT:
        kwargs['kind'] = BatchMembership.LATE_SUPPLEMENT
        kwargs['business_order'] = _next_supplement_order(batch)
        return BatchMembership.objects.create(**kwargs)

    kwargs['kind'] = BatchMembership.LATE_MERGED
    kwargs['business_order'] = business_order
    return BatchMembership.objects.create(**kwargs)


@transaction.atomic
def issue_receipt(batch):
    """
    Freeze the current members of ``batch`` into an immutable receipt.

    Later arrivals update the live batch but never mutate this snapshot, so the
    receipt can always be re-read in its exact issuance order.
    """
    _, _, BatchReceipt = get_models()
    snapshot = [
        {
            'action_id': membership.action_id,
            'role': membership.role,
            'business_order': membership.business_order,
            'material_number': membership.material_number,
            'kind': membership.kind,
            'is_late': membership.is_late,
        }
        for membership in batch.ordered_memberships()
    ]
    return BatchReceipt.objects.create(
        batch=batch,
        material_numbers=batch.material_numbers(),
        snapshot=snapshot,
    )


def read_receipt(receipt):
    """
    Re-read a receipt in its issuance order, returning the live action rows.

    Actions missing since issuance (e.g. purged) are skipped without reordering
    the remaining snapshot entries.
    """
    Action = apps.get_model('actstream', 'action')
    ordered_ids = receipt.snapshot_action_ids()
    actions = Action.objects.in_bulk(ordered_ids)
    return [actions[action_id] for action_id in ordered_ids
            if action_id in actions]


@transaction.atomic
def set_batch_public(batch, public):
    """
    Toggle only the visibility of the matching batch.

    Memberships, actions, receipts and every other batch are intentionally left
    untouched.
    """
    batch.public = public
    batch.save(update_fields=['public'])
    return batch


def public_batches():
    """Batches visible on the portal home, newest business batch first."""
    ActionBatch, _, _ = get_models()
    return ActionBatch.objects.filter(public=True)


def paginate_batches(page_number=1, per_page=20, public_only=True):
    """
    Paginate by whole business batches.

    A page never splits a batch and two requests that share a minute but carry
    different batch keys always remain separate items.
    """
    ActionBatch, _, _ = get_models()
    queryset = ActionBatch.objects.all()
    if public_only:
        queryset = queryset.filter(public=True)
    offset = (page_number - 1) * per_page
    return queryset[offset:offset + per_page]


def _unpack_member(item, fallback_numbers):
    if isinstance(item, (tuple, list)):
        action = item[0]
        role = item[1] if len(item) > 1 else ''
        material_number = item[2] if len(item) > 2 else ''
        return action, role, material_number
    return item, '', _material_for_action(item, fallback_numbers)


def _material_for_action(action, fallback_numbers):
    target_id = str(getattr(action, 'target_object_id', '') or '')
    for number in fallback_numbers:
        if target_id == str(number):
            return str(number)
    return target_id


def _next_supplement_order(batch):
    last = batch.memberships.order_by('-business_order').values_list(
        'business_order', flat=True).first()
    return (last + 1) if last is not None else 0
