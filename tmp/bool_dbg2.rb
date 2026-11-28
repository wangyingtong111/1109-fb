$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'
[:lax, :strict, :strict2].each do |mode|
  Liquid::Environment.default.error_mode = mode
  tag = Liquid::Template.parse('{% render "item" for items, inherit_forloop: false %}').root.nodelist.first
  ctx = Liquid::Context.build
  puts "#{mode}: expr=#{tag.inherit_forloop_expr.inspect} evaluated=#{ctx.evaluate(tag.inherit_forloop_expr).inspect} attrs=#{tag.attributes.inspect}"
end
