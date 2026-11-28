$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  'group' => 'grp inherited=[{{ inherited | inspect }}] {% render "item" for group.items inherit_forloop: inherited %}',
  'item'  => 'p={{ forloop.parentloop.index }}.{{ forloop.index }} ',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% render "group" for groups, inherited: true %}'
t = Liquid::Template.parse(src, environment: env)
puts "true => " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
src2 = '{% render "group" for groups, inherited: false %}'
t2 = Liquid::Template.parse(src2, environment: env)
puts "false => " + t2.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
