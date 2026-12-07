# frozen_string_literal: true

# this file is managed by dry-rb/devtools project

begin
  require "warning"
rescue LoadError
  # The `warning` gem is a development-only dependency. In minimal native
  # test environments it may be absent; the ignore filters are optional and
  # the core `Warning` API used below still works.
  module Warning
    def self.ignore(*_patterns)
      nil
    end
  end
end

Warning.ignore(%r{rspec/core})
Warning.ignore(%r{rspec/mocks})
Warning.ignore(/codacy/)
Warning[:experimental] = false if Warning.respond_to?(:[])
