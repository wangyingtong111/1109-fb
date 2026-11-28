$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# Verify the note break does not increment the note forloop beyond first,
# and item/group forloops keep their own index progression untouched.
partials = {
  'note'  => 'note: idx={{ forloop.index }} parent_item={{ forloop.parentloop.index }} grandparent_group={{ forloop.parentloop.parentloop.index }}{% break %}',
  'item'  => 'item: idx={{ forloop.index }} parent_group={{ forloop.parentloop.index }} | {% render "note" for item.notes inherit_forloop %}',
  'group' => 'group: idx={{ forloop.index }} {% render "item" for group.items inherit_forloop %}',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% render "group" for groups %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [{ 'notes' => [1, 2, 3] }, { 'notes' => [1] }] }] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts out
