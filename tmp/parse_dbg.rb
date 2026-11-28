$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'
[:lax, :strict, :strict2].each do |mode|
  Liquid::Environment.default.error_mode = mode
  tag = Liquid::Template.parse('{% render "item" for items inherit_forloop %}').root.nodelist.first
  puts "#{mode}: inherit_expr=#{tag.inherit_forloop_expr.inspect} for_loop?=#{tag.for_loop?} attrs=#{tag.attributes.inspect}"
  tag2 = Liquid::Template.parse('{% render "item" for items, inherit_forloop: true %}').root.nodelist.first
  puts "#{mode} attr-form: inherit_expr=#{tag2.inherit_forloop_expr.inspect} attrs=#{tag2.attributes.inspect}"
end
