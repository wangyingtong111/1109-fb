require "execjs/version"
require "rbconfig"

module ExecJS
  class Error           < ::StandardError; end
  class RuntimeError              < Error; end
  class ProgramError              < Error; end
  class RuntimeUnavailable < RuntimeError; end
  class ResultError       < RuntimeError; end

  # Receipt returned by the result-aware entry points. It keeps the actual
  # JavaScript return value separate from everything the adapter wrote to its
  # standard streams (its logs) and from the real status of the process.
  #
  # The +value+ is the single, explicitly delivered result. Log lines that only
  # happen to look like results are never promoted to +value+, so callers never
  # have to guess which line is trustworthy.
  class Result
    attr_reader :value, :logs, :status

    def initialize(value, logs, status)
      @value  = value
      @logs   = logs
      @status = status
    end

    # Whether the process exited successfully, mirroring Process::Status.
    def success?
      status.success?
    end

    # The numeric exit code of the process.
    def exitstatus
      status.exitstatus
    end

    # All output the adapter wrote to its standard streams, preserving the
    # original ordering and contents.
    def output
      logs.join("\n")
    end
  end

  class << self
    def runtime=(runtime)
      raise RuntimeUnavailable, "#{runtime.name} is unavailable on this system" unless runtime.available?
      @runtime = runtime
    end

    def exec(source, options = {})
      runtime.exec(source, options)
    end

    def exec_result(source, options = {})
      runtime.exec_result(source, options)
    end

    def eval(source, options = {})
      runtime.eval(source, options)
    end

    def compile(source, options = {})
      runtime.compile(source, options)
    end

    def root
      @root ||= File.expand_path("..", __FILE__)
    end

    def windows?
      @windows ||= RbConfig::CONFIG["host_os"] =~ /mswin|mingw/
    end

    def cygwin?
      @cygwin ||= RbConfig::CONFIG["host_os"] =~ /cygwin/
    end
  end
end
