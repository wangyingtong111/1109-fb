$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

partials = {
  'group' => '{% render "item" for group.items inherit_forloop %}',
  'item'  => '{{ forloop.parentloop.index }}.{{ forloop.index }} ',
}
assigns = { 'groups' => [{ 'items' => [1, 2] }] }

[:lax, :strict, :strict2].each do |mode|
  Liquid::Environment.default.error_mode = mode
  fs = StubFS.new(partials)
  env = Liquid::Environment.build(file_system: fs)
  src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
  t = Liquid::Template.parse(src, environment: env)
  out = t.render!(Liquid::Context.build(static_environments: assigns, environment: env, registers: Liquid::Registers.new(file_system: fs)))
  puts "#{mode}: #{out.inspect}"
end
