$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

partials = {
  # note level (3rd render-for): break on first note, then print the still-unchanged chain
  'note' => 'n{{ forloop.index }}' \
            '{% if forloop.first %}{% break %}{% endif %}' \
            '{g={{ forloop.parentloop.parentloop.index }},i={{ forloop.parentloop.index }},note={{ forloop.index }}}',
  # item level (2nd render-for): reassign forloop locally, render notes, then prove outer chain intact
  'item' => 'i{{ forloop.index }}' \
            '{% assign forloop = "x" %}' \
            '{% render "note" for item.notes inherit_forloop %}' \
            '[g={{ forloop.parentloop.index }},i={{ forloop.index }},first={{ forloop.first }},last={{ forloop.last }}]',
  'group' => 'G{{ forloop.index }}{% render "item" for group.items inherit_forloop %}',
}

source = '{% render "group" for groups %}' \
         '||outer for:{% for g in groups %}{{ forloop.index }}(first={{ forloop.first }},last={{ forloop.last }}) {% endfor %}'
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
