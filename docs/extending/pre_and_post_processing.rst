Pre-processing and post-processing
===================================

Decorator API
-------------

Data pre-processing and post-processing methods can be registered using the `pre_load <marshmallow.decorators.pre_load>`, `post_load <marshmallow.decorators.post_load>`, `pre_dump <marshmallow.decorators.pre_dump>`, and `post_dump <marshmallow.decorators.post_dump>` decorators.


.. code-block:: python

    from marshmallow import Schema, fields, post_load


    class UserSchema(Schema):
        name = fields.Str()
        slug = fields.Str()

        @post_load
        def slugify_name(self, in_data, **kwargs):
            in_data["slug"] = in_data["slug"].lower().strip().replace(" ", "-")
            return in_data


    schema = UserSchema()
    result = schema.load({"name": "Steve", "slug": "Steve Loria "})
    result["slug"]  # => 'steve-loria'

Passing "many"
--------------

By default, pre- and post-processing methods receive one object/datum at a time, transparently handling the ``many`` parameter passed to the ``Schema``'s `~marshmallow.Schema.dump`/`~marshmallow.Schema.load` method at runtime.

In cases where your pre- and post-processing methods needs to handle the input collection when processing multiple objects, add ``pass_many=True`` to the method decorators.

Your method will then receive the input data (which may be a single datum or a collection, depending on the dump/load call).

.. _enveloping_1:

Example: Enveloping
-------------------

One common use case is to wrap data in a namespace upon serialization and unwrap the data during deserialization.

.. code-block:: python

    from marshmallow import Schema, fields, pre_load, post_load, post_dump


    class BaseSchema(Schema):
        # Custom options
        __envelope__ = {"single": None, "many": None}
        __model__ = User

        def get_envelope_key(self, many):
            """Helper to get the envelope key."""
            key = self.__envelope__["many"] if many else self.__envelope__["single"]
            assert key is not None, "Envelope key undefined"
            return key

        @pre_load(pass_many=True)
        def unwrap_envelope(self, data, many, **kwargs):
            key = self.get_envelope_key(many)
            return data[key]

        @post_dump(pass_many=True)
        def wrap_with_envelope(self, data, many, **kwargs):
            key = self.get_envelope_key(many)
            return {key: data}

        @post_load
        def make_object(self, data, **kwargs):
            return self.__model__(**data)


    class UserSchema(BaseSchema):
        __envelope__ = {"single": "user", "many": "users"}
        __model__ = User
        name = fields.Str()
        email = fields.Email()


    user_schema = UserSchema()

    user = User("Mick", email="mick@stones.org")
    user_data = user_schema.dump(user)
    # {'user': {'email': 'mick@stones.org', 'name': 'Mick'}}

    users = [
        User("Keith", email="keith@stones.org"),
        User("Charlie", email="charlie@stones.org"),
    ]
    users_data = user_schema.dump(users, many=True)
    # {'users': [{'email': 'keith@stones.org', 'name': 'Keith'},
    #            {'email': 'charlie@stones.org', 'name': 'Charlie'}]}

    user_objs = user_schema.load(users_data, many=True)
    # [<User(name='Keith Richards')>, <User(name='Charlie Watts')>]

.. _field_level_processing:

Field-level pre- and post-processing
-------------------------------------

For field-level processing, pass ``pre_load`` and ``post_load``
callables directly to individual fields. This is useful for simple, field-specific
transformations that don't need access to the full schema data.

Each callable receives the field value and returns a transformed value.
You can pass a single callable or a list of callables, which are applied in order.

.. code-block:: python

    from marshmallow import Schema, fields


    class UserSchema(Schema):
        name = fields.Str(pre_load=str.strip)
        birthday = fields.Date(post_load=lambda value: value.year)


    schema = UserSchema()
    result = schema.load({"name": "  Steve  ", "birthday": "1994-05-12"})
    result["name"]  # => 'Steve'
    result["birthday"]  # => 1994


``pre_load`` callables run before the field's deserialization (and before ``allow_none`` is checked),
while ``post_load`` callables run after validation and deserialization.

Like validators, ``pre_load`` and ``post_load`` callables may raise a
`ValidationError <marshmallow.exceptions.ValidationError>`, which will be
stored under the field's key in the errors dictionary.

Raising errors in pre-/post-processor methods
---------------------------------------------

Pre- and post-processing methods may raise a `ValidationError <marshmallow.exceptions.ValidationError>`. By default, errors will be stored on the ``"_schema"`` key in the errors dictionary.

.. code-block:: python

    from marshmallow import Schema, fields, ValidationError, pre_load


    class BandSchema(Schema):
        name = fields.Str()

        @pre_load
        def unwrap_envelope(self, data, **kwargs):
            if "data" not in data:
                raise ValidationError('Input data must have a "data" key.')
            return data["data"]


    sch = BandSchema()
    try:
        sch.load({"name": "The Band"})
    except ValidationError as err:
        err.messages
    # {'_schema': ['Input data must have a "data" key.']}

If you want to store and error on a different key, pass the key name as the second argument to `ValidationError <marshmallow.exceptions.ValidationError>`.

.. code-block:: python

    from marshmallow import Schema, fields, ValidationError, pre_load


    class BandSchema(Schema):
        name = fields.Str()

        @pre_load
        def unwrap_envelope(self, data, **kwargs):
            if "data" not in data:
                raise ValidationError(
                    'Input data must have a "data" key.', "_preprocessing"
                )
            return data["data"]


    sch = BandSchema()
    try:
        sch.load({"name": "The Band"})
    except ValidationError as err:
        err.messages
    # {'_preprocessing': ['Input data must have a "data" key.']}

Pre-/post-processor invocation order
------------------------------------

In summary, the processing pipeline for deserialization is as follows:

1. ``@pre_load(pass_many=True)`` methods
2. ``@pre_load(pass_many=False)`` methods
3. Field-level ``pre_load`` callables
4. Field deserialization (``_deserialize``)
5. Field-level ``validate`` callables and ``@validates`` methods
6. Field-level ``post_load`` callables
7. ``@validates_schema`` methods (schema validators)
8. ``@post_load(pass_many=False)`` methods
9. ``@post_load(pass_many=True)`` methods

The pipeline for serialization is similar, except that the ``pass_many=True`` processors are invoked *after* the ``pass_many=False`` processors and there are no validators.

1. ``@pre_dump(pass_many=False)`` methods
2. ``@pre_dump(pass_many=True)`` methods
3. ``dump(obj, many)`` (serialization)
4. ``@post_dump(pass_many=False)`` methods
5. ``@post_dump(pass_many=True)`` methods


.. warning::

    You may register multiple processor methods on a Schema. By default, **the invocation order of decorated methods of the same type is not guaranteed**: they run in method-name order. Pass a ``depends_on`` argument to a decorator to declare same-group prerequisites, or put the processing steps in the same method for even tighter coupling.

Ordering hooks with ``depends_on``
----------------------------------

When one hook needs another hook of the same type to run first (for example, normalizing units before validating a sum), pass the prerequisite method name as ``depends_on``. A sequence of names is also accepted. The declared prerequisites always run before the dependent hook, regardless of method-name ordering.

.. code-block:: python

    from marshmallow import Schema, fields, pre_load


    class DeclarationSchema(Schema):
        amount = fields.Integer()

        @pre_load
        def normalize_units(self, data, **kwargs):
            data["amount"] = int(data["amount"]) * 10
            return data

        @pre_load(depends_on="normalize_units")
        def validate_sum(self, data, **kwargs):
            ...


    # Even though "validate_sum" sorts before "normalize_units"
    # alphabetically, normalize_units runs first.
    DeclarationSchema().load({"amount": "4"})

``depends_on`` is scoped to the hook's group: a ``pre_load`` hook can only depend on another ``pre_load`` hook, a ``validates_schema`` hook on another ``validates_schema`` hook, and so on. Unknown prerequisites and cyclic ``depends_on`` declarations raise `MarshmallowError <marshmallow.exceptions.MarshmallowError>` when the schema class is created. The resolved invocation order is available on the ``_hooks`` class attribute.

Hooks without a ``depends_on`` declaration keep their previous behavior and run in method-name order, so existing schemas are unaffected.


    .. code-block:: python

        from marshmallow import Schema, fields, pre_load


        # YES
        class MySchema(Schema):
            field_a = fields.Raw()

            @pre_load
            def preprocess(self, data, **kwargs):
                step1_data = self.step1(data)
                step2_data = self.step2(step1_data)
                return step2_data

            def step1(self, data): ...

            # Depends on step1
            def step2(self, data): ...


        # NO
        class MySchema(Schema):
            field_a = fields.Raw()

            @pre_load
            def step1(self, data, **kwargs): ...

            # Depends on step1
            @pre_load
            def step2(self, data, **kwargs): ...
