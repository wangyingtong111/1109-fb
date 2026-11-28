$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# Native for outer. The for injects `group`. Use render "grouppartial" with group
# (a plain render, no own forloop) which inherits the native for's forloop chain.
partials = {
  'grouppartial' => 'G{{ forloop.index }}:' \
                    '{% render "item" for group.items inherit_forloop %}',
  'item'  => '[g{{ forloop.parentloop.index }}-i{{ forloop.index }}]' \
             '{% render "note" for item.notes inherit_forloop %}',
  'note'  => '(gg={{ forloop.parentloop.parentloop.index }},g={{ forloop.parentloop.index }},n={{ forloop.index }})',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% if forloop.last %}{% render "grouppartial" with group inherit_forloop %}{% endif %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [] }, { 'items' => [{ 'notes' => %w[a b] }, { 'notes' => %w[c] }] }] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "native-for + render with => #{out}"
