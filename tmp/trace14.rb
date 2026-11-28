$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# Each level receives its element via the template-named variable.
# group partial gets `group` (a group hash), renders item for group.items
# item partial gets `item` (an item hash), renders note for item.notes
partials = {
  'group' => 'G{{ forloop.index }}:' \
             '{% render "item" for group.items inherit_forloop %}',
  'item'  => 'A{{ forloop.parentloop.index }}-{{ forloop.index }}' \
             '{% render "note" for item.notes inherit_forloop %}',
  'note'  => '(g{{ forloop.parentloop.parentloop.index }}-i{{ forloop.parentloop.index }}-n{{ forloop.index }})',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
# outer render-for over groups; each iteration injects `group`
src = '{% render "group" for groups %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c] }] }, { 'items' => [{ 'notes' => %w[e] }] }] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "=> #{out}"
