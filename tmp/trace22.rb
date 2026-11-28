$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# Correct data flow:
# - native for over groups (forloop = group loop)
# - render "group" WITH the group object (so group partial can access group.items)
# - inside group partial, render "item" for group.items (injects each item as `item`)
# - inside item partial, render "note" for item.notes (injects each note as `note`)
partials = {
  'group' => 'G{{ forloop.index }}:' \
             '{% render "item" for group.items inherit_forloop %}',
  'item'  => '[g{{ forloop.parentloop.index }}-i{{ forloop.index }}]' \
             '{% render "note" for item.notes inherit_forloop %}',
  'note'  => '(gg={{ forloop.parentloop.parentloop.index }},g={{ forloop.parentloop.index }},n={{ forloop.index }})',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" with group inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c] }] }, { 'items' => [{ 'notes' => %w[e] }] }] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "=> #{out}"
