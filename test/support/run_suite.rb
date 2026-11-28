# frozen_string_literal: true

# Local-only full-suite runner for environments without the bundled mocha /
# test_declarative gems. Uses a fixed seed so results are reproducible.
#
# Usage:
#   ruby -Itest/support -Ilib -Itest test/support/run_suite.rb

$LOAD_PATH.unshift(__dir__)
$LOAD_PATH.unshift(File.expand_path('../..', __dir__) + '/lib')
require_relative 'test_helper'

Minitest.seed = 1

Dir.glob(File.expand_path('../**/*_test.rb', __dir__))
  .reject { |path| path.include?('support') }
  .sort
  .each { |path| require path }
