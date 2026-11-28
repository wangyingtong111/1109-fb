$LOAD_PATH.unshift(File.join(Dir.pwd, "lib"))
$LOAD_PATH.unshift(File.join(Dir.pwd, "test"))
require "test_helper"
pattern = File.join(Dir.pwd, "test", "{integration,unit}", "**", "*_test.rb")
files = Dir.glob(pattern).reject { |f| f.end_with?("expression_test.rb") }.sort
files.select! { |f| ENV["KEEP"].nil? || ENV["KEEP"].split("|").any? { |k| f.include?(k) } }
files.each { |f| require f }
