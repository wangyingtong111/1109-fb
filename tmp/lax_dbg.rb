$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'
Liquid::Environment.default.error_mode = :strict
# replicate lax parse flow
markup = '"item" for items, inherit_forloop: false'
INHERIT = ["inherit_forloop", "inherit"]
working = markup.gsub(/\b(?:#{INHERIT.join("|")})\b/o) { "" }
puts "after gsub=#{working.inspect}"
working.scan(Liquid::TagAttributes) do |key, value|
  puts "scan key=#{key.inspect} value=#{value.inspect}"
end
