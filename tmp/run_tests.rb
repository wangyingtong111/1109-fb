# Offline test runner: loads the shim and then every test file given as ARGV.
require File.expand_path('shim', __dir__)

ARGV.each do |file|
  require File.expand_path(file, Dir.pwd)
end
