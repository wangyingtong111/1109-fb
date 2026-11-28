$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

partials = {
  'group'   => 'G{{ forloop.index }}:' \
               '{% render "item" for group.items inherit_forloop %}',
  'item'    => '[A{{ forloop.parentloop.parentloop.index }}-{{ forloop.parentloop.index }}.{{ forloop.index }}]' \
               '{% render "note" for item.notes inherit_forloop %}' \
               '{% render "plain" for item.notes %}',
  'note'    => '(g{{ forloop.parentloop.parentloop.index }}-i{{ forloop.parentloop.index }}-n{{ forloop.index }})',
  'plain'   => 'p{{ forloop.parentloop.index }}:{{ forloop.index }};',
}

source = '{% render "group" for groups %}'
assigns = {
  'groups' => [
    { 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c d] }] },
    { 'items' => [{ 'notes' => %w[e f] }, { 'notes' => %w[g h] }, { 'notes' => %w[i j] }] },
  ],
}

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(name); @h.fetch(name); end
end
fs = StubFS.new(partials)

env = Liquid::Environment.build(file_system: fs)
t = Liquid::Template.parse(source, environment: env)
puts t.render!(Liquid::Context.build(static_environments: assigns, environment: env, registers: Liquid::Registers.new(file_system: fs)))
