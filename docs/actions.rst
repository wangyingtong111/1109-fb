
Generating Actions
==================

Generating actions can be done using `Django signals <https://docs.djangoproject.com/en/dev/topics/signals/>`__.
A special ``action`` signal is provided for creating the actions.

.. code-block:: python

    from django.db.models.signals import post_save
    from actstream import action
    from myapp.models import MyModel

    # MyModel has been registered with actstream.registry.register

    def my_handler(sender, instance, created, **kwargs):
        action.send(instance, verb='was saved')

    post_save.connect(my_handler, sender=MyModel)

There are several ways to generate actions in your code. You can do it through custom forms or by overriding predefined model methods, such as Model.save(). More on this last option can be found here: <https://docs.djangoproject.com/en/dev/topics/db/models/#overriding-predefined-model-methods>.

The logic is to simply import the action signal and send it with your actor, verb, target, and any other important arguments.


.. code-block:: python

    from actstream import action
    from myapp.models import Group, Comment

    # User, Group & Comment have been registered with
    # actstream.registry.register

    action.send(request.user, verb='reached level 10')

    ...

    group = Group.objects.get(name='MyGroup')
    action.send(request.user, verb='joined', target=group)

    ...

    comment = Comment.create(text=comment_text)
    action.send(request.user, verb='created comment', action_object=comment, target=group)


Actions are stored in a single table in the database using `Django's ContentType framework <https://docs.djangoproject.com/en/dev/ref/contrib/contenttypes/>`_
and `GenericForeignKeys <https://docs.djangoproject.com/en/dev/ref/contrib/contenttypes/#django.contrib.contenttypes.fields.GenericForeignKey>`_ to create associations with different models in your project.

Actions are generated in a manner independent of how you wish to query them so they can be queried later to generate different streams based on all possible associations.


Idempotent registration
=======================

If the same command may be delivered more than once (for example when a
frontend and a review system each confirm the same list), you can register
actions idempotently by passing ``idempotency_source`` and
``idempotency_key`` together.

.. code-block:: python

    action.send(request.user, verb='reviewed', target=group,
                idempotency_source='import', idempotency_key='K1')

The first successful call creates the action and stores the intent (the verb
plus the actor, target and action_object roles with their concrete object
classes) in an ``ActionIdempotency`` record, scoped by the ``(source, key)``
pair:

- Re-sending the same command from the same source returns the original
  action untouched; its timestamp and extra data are never overwritten and
  no duplicate row is created.
- A different source may use the same key for its own command, so two
  systems can each register their own ``K1`` action.
- Re-using a source/key pair with a different verb, actor, target or
  action_object raises
  :class:`actstream.exceptions.IdempotencyConflict`, whose ``changed``
  attribute lists the roles that differ from the original intent.
- The action and its idempotency record are written in one transaction, so
  a rolled back batch can simply re-send the original command; commands
  that never succeeded leave no registration behind.

Existing registrations can be queried through the ``ActionIdempotency``
model.

.. code-block:: python

    from actstream.models import ActionIdempotency

    record = ActionIdempotency.objects.get(source='import', key='K1')
    record.action  # the action created by the first successful command

Calls without ``idempotency_source``/``idempotency_key`` keep the previous
behavior and create a new action on every call.
