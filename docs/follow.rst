Following/Unfollowing Objects
=============================

Creating or deleting the link between a ``User`` and any particular object is as easy as calling a function:

.. code-block:: python

    from actstream.actions import follow, unfollow

    # Follow the group (where it is an actor).
    follow(request.user, group)

    # Stop following the group.
    unfollow(request.user, group)

By default, ``follow`` only follows the object where it is an actor. To also
include activity stream items where the object is the target or action_object,
set the ``actor_only`` parameter to ``False``:

.. code-block:: python

    # Follow the group wherever it appears in activity.
    follow(request.user, group, actor_only=False)

Calling ``follow`` again for the same user, object, and ``flag`` updates the
existing relationship in place. Its primary key and ``started`` value stay
unchanged, and a ``started following`` action is emitted only when the
``actor_only`` role actually changes. Calling it again with the same role is
a no-op. The returned ``Follow`` exposes ``outcome`` as ``created``,
``updated``, ``unchanged``, or ``replayed``.

Role changes from a previously loaded view can use an optimistic version check
and an idempotency key:

.. code-block:: python

    follow(
        request.user, group, actor_only=False, flag='news',
        request_id='scope-42', expected_actor_only=True,
        expected_version=0,
    )

``request_id`` can be retried safely: once a decision has been stored, replaying
that request id returns the current relationship without changing its role or
emitting another action. ``expected_actor_only`` and ``expected_version`` cause
``FollowVersionConflict`` when the view that supplied the request is stale.
The first versioned change stores the previous role on the relationship and
includes ``previous_actor_only`` (also available as ``old_actor_only``) and
``actor_only_version`` in the action data when JSON fields are enabled.

You can also just make a request to the ``actstream_follow`` view while authenticated.
The request can use either ``GET`` or ``POST``.

.. code-block:: bash

    curl -X GET http://localhost:8000/activity/follow/<content_type_id>/<object_id>/ # Follow
    curl -X GET http://localhost:8000/activity/unfollow/<content_type_id>/<object_id>/?next=/blog/ # Unfollow and redirect

If you wish to pass the ``actor_only`` parameter, the procedure is identical, only you will use ``follow_all`` and ``unfollow_all`` in your request.
For example:

.. code-block:: bash

    curl -X GET http://localhost:8000/activity/follow_all/<content_type_id>/<object_id>/ # Follow
    curl -X GET http://localhost:8000/activity/unfollow_all/<content_type_id>/<object_id>/?next=/blog/ # Unfollow and redirect


Then the current logged in user will follow the actor defined by ``content_type_id`` & ``object_id``. Optional ``next`` parameter is URL to redirect to.

The follow views return ``201`` when a relationship is created and ``200``
when an existing relationship is updated, left unchanged, or replayed.
``X-Actstream-Follow-Outcome`` reports the outcome and
``X-Actstream-Actor-Only-Version`` reports the committed role version.
The optional ``request_id``, ``expected_actor_only``, and
``expected_version`` parameters are accepted from the query string or form
body.

There is also a function ``actstream.actions.unfollow`` which removes the link and takes the same arguments as ``actstream.actions.follow``

Now to retrieve the follower/following relationships you can use the convenient accessors

.. code-block:: python

    from actstream.models import following, followers

    followers(request.user) # returns a list of Users who follow request.user
    following(request.user) # returns a list of actors who request.user is following

To limit the actor models for the following relationship, just pass the model classes

.. code-block:: python

    from django.contrib.auth.models import User, Group

    following(request.user, User) # returns a list of users who request.user is following
    following(request.user, Group) # returns a list of groups who request.user is following
