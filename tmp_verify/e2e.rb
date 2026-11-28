$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

partials = {
  # group (level 1 render-for) -> item (level 2, explicit inherit) -> note (level 3, explicit inherit)
  'group' => 'G{{ forloop.index }}:' \
             '{% render "item" for group.items inherit_forloop %}',
  'item'  => ' A{{ forloop.parentloop.index }}-{{ forloop.index }}' \
             '{% render "note" for item.notes inherit_forloop %}' \
             '{% render "plain" for item.notes %}',
  'note'  => '[gg{{ forloop.parentloop.parentloop.index }}-g{{ forloop.parentloop.index }}-n{{ forloop.index }}]',
  # same-ish template without inheritance: must only see its own loop
  'plain' => 'p{{ forloop.parentloop | default: "-" }}:{{ forloop.index }};',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
groups = [
  { 'items' => [{ 'notes' => [1] }] },
  { 'items' => (1..3).map { { 'notes' => [1, 2] } } },
]
out = Liquid::Template.parse('{% render "group" for groups %}', environment: env)
  .render!(Liquid::Context.build(static_environments: { 'groups' => groups }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
puts out
