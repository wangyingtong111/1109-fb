``pyproject_hooks``
===================

.. autoclass:: pyproject_hooks.BuildBackendHookCaller
   :special-members: __init__
   :members:

.. _Subprocess Runners:

Subprocess Runners
------------------

A subprocess runner is a function that is expected to execute the subprocess. They are typically used for controlling how output is presented from the subprocess.

The subprocess runners provided out-of-the-box with this library are:

.. autofunction:: pyproject_hooks.default_subprocess_runner(...)
.. autofunction:: pyproject_hooks.quiet_subprocess_runner(...)

Custom Subprocess Runners
^^^^^^^^^^^^^^^^^^^^^^^^^

It is possible to provide a custom subprocess runner, that behaves differently. The expected protocol for subprocess runners is as follows:

.. function:: subprocess_runner_protocol(cmd, cwd=None, extra_environ=None)
   :noindex:

   :param cmd: The command and arguments to execute, as would be passed to :func:`subprocess.run`.
   :type cmd: typing.Sequence[str]
   :param cwd: The working directory that must be used for the subprocess.
   :type cwd: typing.Optional[str]
   :param extra_environ: Mapping of environment variables (name to value) which must be set for the subprocess execution.
   :type extra_environ: typing.Optional[typing.Mapping[str, str]]

   :rtype: None

Since this codebase is currently Python 3.7-compatible, the type annotation for this protocol is only available to type checkers. To annotate a variable as a subprocess runner, you can do something along the lines of:

.. code-block:: python

   from typing import TYPE_CHECKING

   if TYPE_CHECKING:
      from pyproject_hooks import SubprocessRunner

   # Example usage
   def build(awesome_runner: "SubprocessRunner") -> None:
      ...

Exceptions
----------

Each exception has public attributes with the same name as their constructors.

.. autoexception:: pyproject_hooks.BackendUnavailable
.. autoexception:: pyproject_hooks.HookMissing
.. autoexception:: pyproject_hooks.UnsupportedOperation

Subprocess failures
^^^^^^^^^^^^^^^^^^^

When a hook runs in a subprocess there are two distinct ways the call can fail,
exposed as separate exception classes so callers never have to parse terminal
output. Both inherit from :exc:`pyproject_hooks.HookCallError` and carry a
boolean ``retryable`` attribute.

* :exc:`pyproject_hooks.SubprocessRunnerError` (``retryable=True``): the
  subprocess runner failed before the hook could run, and nothing was written
  to the output directories. The original error raised by the runner is kept on
  ``runner_error`` (and as the exception cause); retrying the call is safe.
* :exc:`pyproject_hooks.HookResultUnavailable` (``retryable=False``): the hook
  process got far enough that it may already have written its real artifacts,
  but the JSON result could not be read back. ``new_artifacts`` lists the files
  that appeared in the hook's output directories during the call (pre-existing
  files are excluded); inspect those instead of blindly rebuilding. Any error
  encountered while reading the result is kept on ``result_error``.

.. autoexception:: pyproject_hooks.HookCallError
.. autoexception:: pyproject_hooks.SubprocessRunnerError
.. autoexception:: pyproject_hooks.HookResultUnavailable
