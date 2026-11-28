$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

partials = {
  'note'  => 'n{{ forloop.parentloop.parentloop.index }}.{{ forloop.parentloop.index }}.{{ forloop.index }} ',
  'item'  => '{% render "note" for item.notes inherit_forloop %}',
  'group' => '{% render "item" for group.items inherit_forloop %}',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}' \
      'outer{{ forloop.index }}(first={{ forloop.first }},last={{ forloop.last }})|' \
      '{% render "group" with group inherit_forloop %}' \
      'back{{ forloop.index }}(first={{ forloop.first }},last={{ forloop.last }}) ' \
      '{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [
    { 'items' => [{ 'notes' => [1] }, { 'notes' => [1] }] },
    { 'items' => [{ 'notes' => [1] }] },
  ] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "outer resume => #{out}"
