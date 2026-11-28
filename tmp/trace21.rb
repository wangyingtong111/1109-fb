$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
# What does the group render-for inject? It injects each element as variable named after template ("group")
partials = {
  'group' => 'group_var=[{{ group | inspect }}] group_items=[{{ group.items | inspect }}]',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for grp in groups %}{% render "group" for grp.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1, 2] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
