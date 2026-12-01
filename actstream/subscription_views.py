
"""
Read-only entry points for interval-aware personal streams and receipts.

None of these views mutate a subscription.  Switching between the personal
feed and the full-history archive only changes what is read.
"""
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.shortcuts import get_object_or_404, render
from django.utils.dateparse import parse_datetime

from actstream import subscriptions
from actstream.subscription_models import Notification

USER_MODEL = get_user_model()


def _moment(request, name):
    raw = request.GET.get(name)
    if not raw:
        return None
    moment = parse_datetime(raw)
    return moment


@login_required
def personal_feed(request):
    """
    Personal feed: only actions that happened while a subscription was live.

    Optional query params:
      * ``at``  - reconstruct subscriptions effective at this business time.
      * ``as_of`` - additionally limit to what the system knew by this time.
    """
    moment = _moment(request, 'at')
    as_of = _moment(request, 'as_of')
    action_list = subscriptions.personal_stream(
        request.user, moment=moment, as_of=as_of)
    return render(request, 'actstream/actor.html', {
        'ctype': ContentType.objects.get_for_model(USER_MODEL),
        'action_list': action_list,
        'actor': request.user,
        'feed_mode': 'personal',
    })


@login_required
def full_history(request):
    """
    Full archive of every object the user has ever subscribed to.

    Effective intervals are ignored on purpose so old material stays visible.
    This view is strictly read-only.
    """
    action_list = subscriptions.full_history_stream(request.user)
    return render(request, 'actstream/actor.html', {
        'ctype': ContentType.objects.get_for_model(USER_MODEL),
        'action_list': action_list,
        'actor': request.user,
        'feed_mode': 'history',
    })


@login_required
def receipt(request, notification_id):
    """
    Show an immutable notification receipt, including every source interval.
    """
    notification = get_object_or_404(
        Notification, pk=notification_id, user=request.user)
    return render(request, 'actstream/receipt.html', {
        'notification': notification,
    })
