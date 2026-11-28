# frozen_string_literal: true

# Test-only stand-in for the `test_declarative` gem, which provides the
# `test "name"` DSL used throughout this gem's suite. Defining it directly on
# Module ensures it wins over the built-in Kernel#test command.
require 'minitest'

Module.prepend(Module.new do
  define_method(:test) do |name, &block|
    test_name = "test_#{name.gsub(/\s+/, '_')}".to_sym
    raise "#{test_name} is already defined in #{self}" if method_defined?(test_name)

    define_method(test_name, &block) if block
  end
end)
