$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
# dynamic flag: flag assigned in OUTER template, but render runs in isolated context
partials = {
  'group' => '{% render "item" for group.items inherit_forloop: flag %}',
  'item'  => 'p={{ forloop.parentloop.index }}.{{ forloop.index }} ',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% assign flag = true %}{% render "group" for groups %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
