module Dentaku
  module AST
    # Receipt returned when a named function is replaced with a new rule
    # version. It records the version boundary so callers can tell the binding
    # a fresh parse uses from the one retained for replaying saved formulas,
    # plus every cached expression whose parse referenced the function.
    class FunctionUpdate
      attr_reader :name, :previous_version, :version, :affected

      def initialize(name, previous_version, version, affected = [])
        @name = name.to_s.downcase
        @previous_version = previous_version
        @version = version
        @affected = affected.dup
      end

      # the binding that newly parsed formulas now resolve to
      def current_version
        version
      end

      def changed?
        previous_version != version
      end

      def to_h
        {
          name: name,
          previous_version: previous_version,
          version: version,
          affected: affected.dup
        }
      end

      def inspect
        "#<#{self.class} name=#{name.inspect} " \
          "previous_version=#{previous_version.inspect} version=#{version.inspect} " \
          "affected=#{affected.inspect}>"
      end
    end
  end
end
