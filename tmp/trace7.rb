$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# Level 1: outer is a native for, render group without nesting item
fs = StubFS.new({ 'group' => 'GFL=[{{ forloop }}] IDX=[{{ forloop.index }}]' })
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "L1 outer=for: " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))

# Level 1b: outer is render-for (no native for)
fs2 = StubFS.new({ 'group' => 'GFL=[{{ forloop }}] IDX=[{{ forloop.index }}]' })
env2 = Liquid::Environment.build(file_system: fs2)
src2 = '{% render "group" for groups %}'
t2 = Liquid::Template.parse(src2, environment: env2)
puts "L1 outer=render: " + t2.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env2, registers: Liquid::Registers.new(file_system: fs2)))
