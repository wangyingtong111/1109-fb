$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module RenderDbg
  def render_tag(context, output)
    template_name = @template_name_expr
    variable = @variable_name_expr ? context.evaluate(@variable_name_expr) : nil
    if template_name == 'item'
      warn "ITEM variable=#{variable.inspect[0,60]} each=#{variable.respond_to?(:each)} count=#{variable.respond_to?(:count) ? variable.count : 'n/a'} is_for=#{for_loop?}"
    end
    super
  end
end
Liquid::Render.prepend(RenderDbg)

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  'group' => '{% render "item" for group.items inherit_forloop %}',
  'item'  => 'IDX=[{{ forloop.index }}]',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
