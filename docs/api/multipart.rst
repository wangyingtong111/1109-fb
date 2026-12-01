.. _multipart:

Multipart Forms
===============

Falcon features easy and efficient access to submitted multipart forms by using
:class:`~falcon.media.MultipartFormHandler` to handle the
``multipart/form-data`` :ref:`media <media>` type. This handler is enabled by
default, allowing you to use ``req.get_media()`` to iterate over the
:class:`body parts <falcon.media.multipart.BodyPart>` in a form:

.. tab-set::

    .. tab-item:: WSGI
        :sync: wsgi

        .. code:: python

            form = req.get_media()
            for part in form:
                if part.content_type == 'application/json':
                    # Body part is a JSON document, do something useful with it
                    resp.media = part.get_media()
                elif part.name == 'datafile':
                    while True:
                        # Do something with the uploaded data (file)
                        chunk = part.stream.read(8192)
                        if not chunk:
                            break
                        feed_data(chunk)
                elif part.name == 'imagedata':
                    # Store this body part in a file.
                    filename = os.path.join(UPLOAD_PATH, part.secure_filename)
                    with open(filename, 'wb') as dest:
                        part.stream.pipe(dest)
                else:
                    # Do something else
                    form_data[part.name] = part.text

    .. tab-item:: ASGI
        :sync: asgi

        .. code:: python

            form = await req.get_media()
            async for part in form:
                if part.content_type == 'application/json':
                    # Body part is a JSON document, do something useful with it
                    resp.media = await part.get_media()
                elif part.name == 'datafile':
                    # Do something with the uploaded data (file)
                    async for chunk in part.stream:
                        await feed_data(chunk)
                elif part.name == 'imagedata':
                    # Store this body part in a file.
                    filename = os.path.join(UPLOAD_PATH, part.secure_filename)
                    async with aiofiles.open(filename, 'wb') as dest:
                        await part.stream.pipe(dest)
                else:
                    # Do something else
                    form_data[part.name] = await part.text

.. note::
   Rather than being read in and buffered all at once, the request stream is
   only consumed on-demand, while iterating over the body parts in the form.

   For each part, you can choose whether to read the whole part into memory,
   write it out to a file, or :ref:`upload it to the cloud
   <multipart_cloud_upload>`. Falcon offers straightforward support for all
   of these scenarios.

Replayable Read Plans
---------------------

Some applications need to inspect a form before committing it, for example to
show the submitted attachments and text fields for review. Since multipart
parts are read from the same non-seekable request stream, advancing past one
part may make its input unavailable to a later save callback.

Call :meth:`~falcon.media.multipart.MultipartForm.read_plan` to preflight the
form into a replayable plan. The plan preserves submission order and allows
duplicate field names to be located separately, while only a bounded amount of
each part is retained in memory before spooling to a temporary file:

.. tab-set::

    .. tab-item:: WSGI
        :sync: wsgi

        .. code:: python

            form = req.get_media()
            plan = form.read_plan()

            # Preflight: inspect metadata, or read selected parts for review.
            for part in plan:
                review(part.name, part.filename, part.content_type)

            # Commit: every part can be read again in the original order.
            saved = plan.save(lambda part: backend.save(part.name, part.stream))

            # Close temporary streams when the review is cancelled or complete.
            plan.cancel()

    .. tab-item:: ASGI
        :sync: asgi

        .. code:: python

            form = await req.get_media()
            plan = await form.read_plan()

            async for part in plan:
                await review(part.name, part.filename, part.content_type)

            saved = await plan.save_async(
                lambda part: backend.save(part.name, part.stream)
            )
            plan.cancel()

Parts with the same name can be retrieved together with
:meth:`~falcon.media.multipart.MultipartFormReadPlan.getall`. A plan is also a
context manager. If a save callback raises, the original exception is
propagated and no part is reported as :attr:`~falcon.media.multipart.BodyPart.received`.
The regular iterator (``for part in form``) remains fully streaming and keeps
its low overhead for applications that do not need to replay parts.

Multipart Form and Body Part Types
----------------------------------

.. tab-set::

    .. tab-item:: WSGI
        :sync: wsgi

        .. autoclass:: falcon.media.multipart.MultipartForm
            :members:

        .. autoclass:: falcon.media.multipart.BodyPart
            :members:

    .. tab-item:: ASGI
        :sync: asgi

        .. autoclass:: falcon.asgi.multipart.MultipartForm
            :members:

        .. autoclass:: falcon.asgi.multipart.BodyPart
            :members:

.. autoclass:: falcon.media.multipart.MultipartFormReadPlan
    :members:

.. _multipart_parser_conf:

Parser Configuration
--------------------

Similar to :class:`falcon.App`\'s :attr:`~falcon.App.req_options` and
:attr:`~falcon.App.resp_options`, instantiating a
:class:`~falcon.media.MultipartFormHandler` also fills its
:attr:`~falcon.media.MultipartFormHandler.parse_options` attribute with a set
of sane default values suitable for many use cases out of the box. If you need
to customize certain form parsing aspects of your application, the preferred
way is to directly modify the properties of this attribute on the media handler
(parser) in question:

.. code:: python

    import falcon
    import falcon.media

    handler = falcon.media.MultipartFormHandler()

    # Assume text fields to be encoded in latin-1 instead of utf-8
    handler.parse_options.default_charset = 'latin-1'

    # Allow an unlimited number of body parts in the form
    handler.parse_options.max_body_part_count = 0

    # Afford parsing msgpack-encoded body parts directly via part.get_media()
    extra_handlers = {
        falcon.MEDIA_MSGPACK: falcon.media.MessagePackHandler(),
    }
    handler.parse_options.media_handlers.update(extra_handlers)

In order to use your customized handler in an app, simply replace the default
handler for ``multipart/form-data`` with the new one:

.. tab-set::

    .. tab-item:: WSGI
        :sync: wsgi

        .. code:: python

            app = falcon.App()

            # handler is instantiated and configured as per the above snippet
            app.req_options.media_handlers[falcon.MEDIA_MULTIPART] = handler

    .. tab-item:: ASGI
        :sync: asgi

        .. code:: python

            app = falcon.asgi.App()

            # handler is instantiated and configured as per the above snippet
            app.req_options.media_handlers[falcon.MEDIA_MULTIPART] = handler

.. tip::
    For more information on customizing media handlers, see also:
    :ref:`custom_media_handlers`.

Parsing Options
---------------

.. autoclass:: falcon.media.multipart.MultipartParseOptions
    :members:

Parsing Errors
--------------

.. autoclass:: falcon.MultipartParseError
    :members:
