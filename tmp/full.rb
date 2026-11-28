$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

partials = {
  # level 1: group render-for. Injects each group hash as `group`.
  'group' => 'G{{ forloop.index }}:' \
             '{% render "item" for group.items inherit_forloop %}',
  # level 2: item render-for. Injects each item hash as `item`.
  'item'  => ' A{{ forloop.parentloop.index }}-{{ forloop.index }}' \
             '{% render "note" for item.notes inherit_forloop %}',
  # level 3: note render-for. Injects each note hash as `note`.
  'note'  => ' [gg{{ forloop.parentloop.parentloop.index }}-g{{ forloop.parentloop.index }}-n{{ forloop.index }}]',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)

groups = [
  { 'items' => (1..1).map { |i| { 'notes' => [{ 'v' => 'x' }] } } },
  { 'items' => (1..3).map { |i| { 'notes' => (1..2).map { |j| { 'v' => 'y' } } } } },
]
src = '{% render "group" for groups %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(static_environments: { 'groups' => groups }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
puts "=> #{out}"
