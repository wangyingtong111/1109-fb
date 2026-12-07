# frozen_string_literal: true

module Zeitwerk
  # Value object returned by `Zeitwerk::Loader#unload` and
  # `Zeitwerk::Loader#reload`. It summarizes what happened in the unloading
  # of one generation.
  #
  # When callback errors are collected (see `on_unload_error:`), `failures`
  # has one entry per callback that raised. Otherwise, `failures` is empty
  # because the first error is propagated instead.
  #
  # `unloaded` contains the absolute paths of the constants that belonged to
  # the unloaded generation and for which `on_unload` callbacks were invoked.
  #
  class UnloadReport
    # Absolute paths whose constants were unloaded and had callbacks.
    #
    #: Array[String]
    attr_reader :unloaded

    # Entries that collect the errors raised by callbacks, each one associated
    # to the constant and value involved at the time.
    #
    #: Array[UnloadFailure]
    attr_reader :failures

    #: (?Array[String], ?Array[UnloadFailure]) -> void
    def initialize(unloaded = [], failures = [])
      @unloaded = unloaded
      @failures = failures
    end

    #: () -> bool
    def failures?
      !failures.empty?
    end
  end

  # Represents an error raised by an `on_unload` callback while collecting
  # callback errors. It keeps the context in which the callback was invoked.
  #
  class UnloadFailure
    # Constant path of the constant being unloaded.
    #
    #: String
    attr_reader :cpath

    # Value stored in the constant when the callback was invoked.
    #
    #: top
    attr_reader :value

    # Absolute path of the file or directory that backed the constant.
    #
    #: String
    attr_reader :abspath

    # The error raised by the callback.
    #
    #: Exception
    attr_reader :error

    #: (String, top, String, Exception) -> void
    def initialize(cpath, value, abspath, error)
      @cpath   = cpath
      @value   = value
      @abspath = abspath
      @error   = error
    end
  end
end
