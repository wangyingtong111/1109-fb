$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  'group' => 'G{{ forloop.index }}:{% render "item" for group.items inherit_forloop %}',
  'item'  => 'A{{ forloop.parentloop.index }}-{{ forloop.index }}{% render "note" for item.notes inherit_forloop %}',
  'note'  => '(g{{ forloop.parentloop.parentloop.index }}-i{{ forloop.parentloop.index }}-n{{ forloop.index }})',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
# native for outer, only last group rendered to prove group number 2 is read
src = '{% for group in groups %}{% if forloop.last %}{% render "group" for group.items inherit_forloop %}{% endif %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [] }, { 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c] }] }] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "=> #{out}"
