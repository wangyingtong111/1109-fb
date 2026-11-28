$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# continue inside render-for: should it stop? Confirm current behavior (we only break on BreakInterrupt)
partials = {
  'note' => 'n{{ forloop.index }}{% if forloop.first %}{% continue %}{% endif %}X',
  'item' => 'i[{% render "note" for item.notes inherit_forloop %}]',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
t = Liquid::Template.parse('{% render "item" for items %}', environment: env)
puts "continue in render-for => " + t.render!(Liquid::Context.build(static_environments: { 'items' => [{ 'notes' => [1, 2, 3] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
