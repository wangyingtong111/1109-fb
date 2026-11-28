$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end

# Same template "cell" used by an inheriting and a non-inheriting adjacent component
partials = {
  'cell'  => '{{ forloop.index }}/{{ forloop.parentloop | default: "none" }} ',
  'group' => 'inherit:[{% render "cell" for group.items inherit_forloop %}]' \
             'plain:[{% render "cell" for group.items %}]' \
             'inherit-again:[{% render "cell" for group.items inherit_forloop %}]',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% render "group" for groups %}'
t = Liquid::Template.parse(src, environment: env)
out = t.render!(Liquid::Context.build(
  static_environments: { 'groups' => [{ 'items' => [1, 2] }] },
  environment: env,
  registers: Liquid::Registers.new(file_system: fs),
))
puts "sibling isolation => #{out}"
