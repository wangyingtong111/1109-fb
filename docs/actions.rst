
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

Association migrations
----------------------

When two business identifiers are merged after actions have already been
recorded, register the relationship instead of rewriting the actions::

    from actstream.associations import associate, revoke

    associate(old_document, current_document, role='target')
    second = associate(current_document, final_document, role='target')
    revoke(second)

The action keeps its stored GenericForeignKey identity.  Reading
``action.target`` follows the active chain for the ``target`` role, while
``action.original_target`` and the ``target_object_id`` column still identify
the object used when the action happened.  ``str(action)`` and the activity
template keep that original label; ``target_url()`` and
``target_permalink()`` point at the resolved object.  Querying
``target_stream(final_document)`` includes actions stored against historical
predecessors, and ``target_stream(old_document)`` still finds the original
action.

Role-specific associations are considered independently from the global
(role-less) associations.  Revoking an edge changes only later read-time
resolution; no action rows, follow rows or new actions are written.

