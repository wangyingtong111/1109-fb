$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

# strict2 unknown keyword still errors
Liquid::Environment.default.error_mode = :strict2
begin
  Liquid::Template.parse('{% render "s" for items bogus %}')
  puts "ERROR: bogus accepted"
rescue Liquid::SyntaxError => e
  puts "strict2 rejects bogus: OK"
end

# as alias + inherit flag combination
[:lax, :strict, :strict2].each do |mode|
  Liquid::Environment.default.error_mode = mode
  tag = Liquid::Template.parse('{% render "s" for items as thing, inherit_forloop: true %}').root.nodelist.first
  puts "#{mode}: alias=#{tag.alias_name} inherit=#{tag.inherit_forloop?} for=#{tag.for_loop?}"
end

# bare flag before attributes, and multiple attributes
[:lax, :strict, :strict2].each do |mode|
  Liquid::Environment.default.error_mode = mode
  tag = Liquid::Template.parse('{% render "s" for items inherit_forloop, x: 1, y: foo %}').root.nodelist.first
  puts "#{mode} multi: inherit=#{tag.inherit_forloop?} attrs=#{tag.attributes.keys.sort}"
end
