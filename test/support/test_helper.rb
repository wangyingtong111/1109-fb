# frozen_string_literal: true

# Local-only bootstrap used to run the suite without the full bundler
# dependency set (mocha / test_declarative are not installed in this
# environment). The real gems are still declared in the gemspec/Gemfile.
$LOAD_PATH.unshift(File.expand_path('local_stubs', __dir__))
$LOAD_PATH.unshift(File.expand_path('../../lib', __dir__))
$LOAD_PATH.unshift(File.expand_path('..', __dir__))

require 'i18n'
require 'mocha/minitest'
require 'test_declarative'

# Load the gem's standard test helper body minus its `bundler/setup` line.
helper_source = File.read(File.expand_path('../test_helper.rb', __dir__))
helper_source = helper_source.sub(/^require 'bundler\/setup'\n/, '')
eval(helper_source, TOPLEVEL_BINDING, File.expand_path('../test_helper.rb', __dir__))
