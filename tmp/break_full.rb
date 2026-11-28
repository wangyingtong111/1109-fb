$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# Break at note (3rd) level: each item still processes, group still advances, only note loop stops early
partials = {
  'note'  => 'n{{ forloop.index }}{% if forloop.first %}{% break %}{% endif %}X',
  'item'  => 'i{{ forloop.index }}[{% render "note" for item.notes inherit_forloop %}]',
  'group' => 'G{{ forloop.index }}:{% render "item" for group.items inherit_forloop %}',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% render "group" for groups %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [
    { 'items' => [{ 'notes' => [1, 2] }, { 'notes' => [1, 2, 3] }] },
    { 'items' => [{ 'notes' => [1] }] },
  ] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "break at note level => #{out}"

# Break at item (2nd) level: group loop still advances to next group, only item loop stops
partials2 = {
  'item'  => 'i{{ forloop.index }}{% if forloop.first %}{% break %}{% endif %}X',
  'group' => 'G{{ forloop.index }}[{% render "item" for group.items inherit_forloop %}]',
}
fs2 = StubFS.new(partials2)
env2 = Liquid::Environment.build(file_system: fs2)
t2 = Liquid::Template.parse(src, environment: env2)
out2 = t2.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [1, 2, 3] }, { 'items' => [1, 2] }] },
  environment: env2,
  registers: Liquid::Registers.new(file_system: fs2),
))
puts "break at item level => #{out2}"
