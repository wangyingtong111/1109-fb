$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

partials = {
  # innermost note loop: break on first note
  'note_break' => '{% for n in notes %}n{{ forloop.index }}{% break %}{% endfor %}' \
                  '<after g={{ forloop.parentloop.parentloop.index }} i={{ forloop.parentloop.index }}>',
  # innermost note loop: reassign the local forloop position object
  'note_assign' => '{% assign forloop = "hijacked" %}local={{ forloop }};',
  'item_break' => 'i{{ forloop.index }}' \
                  '{% render "note_break" for item.notes inherit_forloop %}' \
                  '{% render "note_assign" for item.notes inherit_forloop %}' \
                  '[parent still g={{ forloop.parentloop.index }} i={{ forloop.index }} first={{ forloop.first }} last={{ forloop.last }}]',
  'group_break' => 'G{{ forloop.index }}{% render "item_break" for group.items inherit_forloop %}',
}

source = '{% render "group_break" for groups %}|outer after: ' \
         '{% for g in groups %}g{{ forloop.index }}(first={{ forloop.first }},last={{ forloop.last }}) {% endfor %}'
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
