require "execjs/version"
require "rbconfig"
require "singleton"

module ExecJS
  class Error           < ::StandardError; end
  class RuntimeError              < Error; end
  class ProgramError              < Error; end
  class RuntimeUnavailable < RuntimeError; end
  class EncodingError       < Error
    attr_accessor :path
  end

  # Sentinel for a value that was declared in JavaScript but had no value
  # (an explicit +undefined+). Distinct from an actual +null+.
  class Undefined
    include Singleton

    def inspect
      "undefined"
    end

    def to_s
      "undefined"
    end
  end

  # Sentinel for an empty slot (a "hole") in a JavaScript sparse array. It is
  # distinct from both +nil+ (an explicit +null+) and {Undefined}.
  class Hole
    include Singleton

    def inspect
      "(hole)"
    end

    def to_s
      ""
    end
  end

  UNDEFINED = Undefined.instance
  HOLE      = Hole.instance

  class << self
    def runtime=(runtime)
      raise RuntimeUnavailable, "#{runtime.name} is unavailable on this system" unless runtime.available?
      @runtime = runtime
    end

    def exec(source, options = {})
      runtime.exec(source, options)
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
