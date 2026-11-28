$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# A component that assigns to forloop; sibling components using same template must be unaffected
partials = {
  # note loop reassigns forloop locally, then later iterations must still see the real loop
  'note'     => '{% assign forloop = "Z" %}n={{ forloop }};',
  'item'     => 'i{{ forloop.index }}(parent={{ forloop.parentloop.index }}):{% render "note" for item.notes inherit_forloop %}after={{ forloop.index }} ',
  'group'    => 'G{{ forloop.index }}:{% render "item" for group.items inherit_forloop %}',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% render "group" for groups %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [{ 'notes' => [1, 2] }, { 'notes' => [1] }] }] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "assignment isolation => #{out}"
