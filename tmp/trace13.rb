$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new
StubFS.class_eval do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# group render-for injects each group element under the template name "group"
# Inside group partial, what variables exist?
partials = {
  'group' => 'vars: group=[{{ group | inspect }}] items=[{{ group.items | inspect }}]',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for g in groups %}{% render "group" for g inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1, 2] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
