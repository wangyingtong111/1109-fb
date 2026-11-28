$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

# Instrument new_isolated_subcontext and the forloop assignment
module Liquid
  class Context
    alias_method :orig_new_iso, :new_isolated_subcontext
    def new_isolated_subcontext(parent_forloop: nil)
      c = orig_new_iso(parent_forloop: parent_forloop)
      warn "    new_subcontext carried_parent=#{parent_forloop&.index || 'nil'}"
      c
    end
  end
  class Render
    alias_method :orig_render_tag, :render_tag
    def render_tag(context, output)
      warn "  Render#render_tag #{@template_name_expr} is_for=#{@is_for_loop} inherit=#{!@inherit_forloop_expr.nil?} context_forloop=#{context['forloop']&.index || 'nil'} carried=#{context.parent_forloop&.index || 'nil'}"
      orig_render_tag(context, output)
    end
  end
end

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
