$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
# native for outer, render "group" with group inherit_forloop (non-loop render)
partials = { 'group' => 'G[{{ forloop | inspect }}] idx={{ forloop.index }} parent={{ forloop.parentloop | default: "nil"}}' }
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" with group inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'x' => 1 }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
