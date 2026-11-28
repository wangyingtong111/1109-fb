$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# Non-inheriting render nested inside an inheriting chain must NOT carry parent_forloop
partials = {
  'isolated' => 'parentloop={{ forloop.parentloop | default: "none" }} idx={{ forloop.index }} ',
  'group'    => '{% render "isolated" for group.items %}',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
out = Liquid::Template.parse('{% render "group" for groups %}', environment: env)
  .render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1, 2] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
puts "no leak: #{out}"

# And a plain render (no for) with flag inside a native for: reads forloop but sibling plain render without flag does not
partials2 = {
  'withflag'    => 'flag:{{ forloop.index }} ',
  'withoutflag' => 'noflag:{{ forloop | default: "none" }} ',
}
fs2 = StubFS.new(partials2)
env2 = Liquid::Environment.build(file_system: fs2)
src2 = '{% for x in items %}{% render "withflag" with x inherit_forloop %}{% render "withoutflag" with x %}{% endfor %}'
out2 = Liquid::Template.parse(src2, environment: env2)
  .render!(Liquid::Context.build(static_environments: { 'items' => [1, 2] }, environment: env2, registers: Liquid::Registers.new(file_system: fs2)))
puts "opt-in boundary: #{out2}"
