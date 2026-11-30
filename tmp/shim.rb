# Minimal shims so the existing test suite can run without mocha /
# test_declarative installed in this offline environment.
require 'minitest/autorun'

module TestDeclarative
  def test(name, &block)
    test_name = "test_#{name.gsub(/\s+/, '_')}"
    raise "#{test_name} is already defined" if method_defined?(test_name) || private_method_defined?(test_name)
    define_method(test_name, &block)
  end
end

Module.include(TestDeclarative)

module Mocha
  module API
    def skip_with_mocha(name)
      puts "SKIP (mocha): #{name}"
    end
  end
end

class Object
  def expects(_method)
    raise 'mocha is unavailable in this offline verification run'
  end

  def stubs(_method = nil)
    raise 'mocha is unavailable in this offline verification run'
  end
end
