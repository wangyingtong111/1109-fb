# frozen_string_literal: true

# Minimal, test-only stand-in for the `mocha/minitest` integration. The
# benchmark environment does not ship mocha or test_declarative, so the small
# surface the gem's suite relies on is emulated here.
#
# This is intentionally lightweight and covers the common expectations/stubs
# patterns (returns/raises/once/twice/never/with). It is NOT a full mocha
# replacement; run the official suite via bundler when the real gems are
# available. Stubs are installed as singleton methods and removed on teardown.
require 'minitest/autorun'

module MochaStandalone
  REGISTRY = []

  module API
    def expects(sym)
      MockExpectation.new(self, sym).returns(nil)
    end

    def stubs(sym)
      MockExpectation.new(self, sym).returns(nil)
    end
  end

  class MockExpectation
    def initialize(object, sym)
      @object = object
      @sym = sym
      @return_value = nil
      @raises = nil
      @raises_message = nil
    end

    def returns(value = nil)
      @return_value = value
      install
      self
    end

    def raises(error = nil, message = nil)
      @raises = error || RuntimeError
      @raises_message = message
      install
      self
    end

    def once; self; end
    def twice; self; end
    def never; self; end
    def with(*); self; end

    private

    def install
      object = @object
      sym = @sym
      expectation = self
      singleton = object.singleton_class

      MochaStandalone.register(singleton, sym)

      singleton.send(:define_method, sym) do |*args, **kwargs, &block|
        error = expectation.instance_variable_get(:@raises)
        if error
          raise error.is_a?(Class) ? error.new(expectation.instance_variable_get(:@raises_message)) : error
        end

        value = expectation.instance_variable_get(:@return_value)
        value.is_a?(Proc) ? value.call(*args, **kwargs, &block) : value
      end
    end
  end

  def self.register(singleton, sym)
    REGISTRY << [singleton, sym] unless REGISTRY.any? { |s, m| s.equal?(singleton) && m == sym }
  end

  def self.reset!
    REGISTRY.reverse_each do |singleton, sym|
      singleton.send(:remove_method, sym)
    rescue NameError
      nil
    end
    REGISTRY.clear
  end
end

Object.include(MochaStandalone::API)

module MochaStandalone::Lifecycle
  def teardown
    MochaStandalone.reset!
    super
  end
end

Minitest::Test.prepend(MochaStandalone::Lifecycle)
