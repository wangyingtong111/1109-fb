$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Dbg
  def render_tag(context, output)
    tn = @template_name_expr
    if inherit_forloop?
      scope_fl = context['forloop']
      carried = context.parent_forloop
      warn "RENDER #{tn}: scope=#{scope_fl&.object_id}(idx#{scope_fl&.index}) carried=#{carried&.object_id}(idx#{carried&.index}) same=#{scope_fl.equal?(carried)}"
    end
    super
  end
end
Liquid::Render.prepend(Dbg)

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  'group' => 'G{{ forloop.index }}:{% render "item" for group.items inherit_forloop %}',
  'item'  => 'A{{ forloop.parentloop.index }}-{{ forloop.index }}',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
