$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

# Parse the group partial and inspect its nested render node
partials = {
  'group' => '{% render "item" for group.items inherit_forloop %}',
  'item'  => 'x',
}
StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)

# parse group directly
g = Liquid::Template.parse(partials['group'], environment: env)
node = g.root.nodelist.first
puts "node=#{node.class} for_loop?=#{node.for_loop?} inherit=#{node.inherit_forloop?} var=#{node.variable_name_expr.inspect}"
