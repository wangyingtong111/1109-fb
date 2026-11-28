$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

# In the group partial (1st render-for, outer=native for), what is forloop?
StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  'group' => 'in-group: own_idx={{ forloop.index }} own_parent={{ forloop.parentloop.index | default: "nil" }}',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1, 2] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
