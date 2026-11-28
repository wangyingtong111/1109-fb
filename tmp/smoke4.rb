$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

partials = {
  # 3rd level (note): break at first note; chain must show grandparent group + parent item
  'note' => 'n{{ forloop.index }}' \
            '{% if forloop.first %}{% break %}{% endif %}X',
  # 2nd level (item): read full 3-level chain, render notes, then re-read own position
  'item' => '{' \
            'g={{ forloop.parentloop.index }},' \
            'i={{ forloop.index }},' \
            'first={{ forloop.first }},last={{ forloop.last }}' \
            '}{% render "note" for item.notes inherit_forloop %}' \
            '{g={{ forloop.parentloop.index }},i={{ forloop.index }},last={{ forloop.last }}}',
  # a sibling component that reassigns forloop locally, must NOT touch this item's loop
  'reassigner' => '{% assign forloop = 999 %}assigned={{ forloop }};',
  'group' => 'G{{ forloop.index }}:' \
             '{% render "item" for group.items inherit_forloop %}' \
             '{% render "reassigner" for group.items %}',
}

source = '{% render "group" for groups %}'
assigns = {
  'groups' => [
    { 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c d] }] },
    { 'items' => [{ 'notes' => %w[e f] }] },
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
