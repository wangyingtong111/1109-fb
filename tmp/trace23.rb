$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  # group render-for: each iteration injects a group hash as `group`
  'group' => 'G{{ forloop.index }}:' \
             '{% render "item" for group.items inherit_forloop %}',
  'item'  => '[g{{ forloop.parentloop.index }}-i{{ forloop.index }}]' \
             '{% render "note" for item.notes inherit_forloop %}',
  'note'  => '(gg={{ forloop.parentloop.parentloop.index }},g={{ forloop.parentloop.index }},n={{ forloop.index }})',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% render "group" for groups %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c] }] }, { 'items' => [{ 'notes' => %w[e] }] }] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "render-for outer => #{out}"

# And with a native for outer that renders only the LAST group, proving grandparent group number 2
partials2 = partials.merge(
  'group' => 'G{{ forloop.parentloop.index }}:' \
             '{% render "item" for group.items inherit_forloop %}'
)
fs2 = StubFS.new(partials2)
env2 = Liquid::Environment.build(file_system: fs2)
src2 = '{% for group in groups %}{% if forloop.last %}{% render "group" for group.items inherit_forloop %}{% endif %}{% endfor %}'
t2 = Liquid::Template.parse(src2, environment: env2)
out2 = t2.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [] }, { 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c] }] }] },
  environment: env2,
  registers: Liquid::Registers.new(file_system: fs2),
))
puts "native-for outer (last only) => #{out2}"
