$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

# lax mode leniency: existing behavior tolerates unknown trailing tokens
Liquid::Environment.default.error_mode = :lax
t = Liquid::Template.parse('{% render "s" for items, known: 1 %}')
tag = t.root.nodelist.first
puts "lax known attr: attrs=#{tag.attributes.keys} inherit=#{tag.inherit_forloop?}"

# render without for/with + bare inherit flag (should parse, no loop)
t2 = Liquid::Template.parse('{% render "s" inherit_forloop %}')
tag2 = t2.root.nodelist.first
puts "plain render + flag: for=#{tag2.for_loop?} inherit_expr=#{tag2.inherit_forloop_expr.inspect}"

# Ensure SYNTAX still raises on truly malformed markup
begin
  Liquid::Template.parse('{% render %}')
  puts "ERROR: empty render accepted"
rescue Liquid::SyntaxError
  puts "empty render rejected: OK"
end
