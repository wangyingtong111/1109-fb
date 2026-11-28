$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'
[:lax, :strict, :strict2].each do |mode|
  Liquid::Environment.default.error_mode = mode
  t = Liquid::Template.parse('{% render "cell" for items inherit_forloop, x: 1 %}')
  puts "#{mode} raw: #{t.root.nodelist.first.raw.inspect}"
end
