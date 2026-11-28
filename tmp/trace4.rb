$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class ForloopDrop
    alias_method :orig_init, :initialize
    def initialize(name, length, parentloop)
      warn "ForloopDrop new name=#{name} len=#{length} parent_idx=#{parentloop&.index || 'NIL'} parent_obj=#{parentloop&.object_id || 'nil'}"
      orig_init(name, length, parentloop)
    end
  end
  class Render
    def render_tag(context, output)
      pf = !@inherit_forloop_expr.nil? ? (context['forloop'] || context.parent_forloop) : nil
      warn "RENDER #{@template_name_expr} scope_fl=#{context['forloop']&.object_id}/#{context['forloop']&.index || 'nil'} parent_forloop=#{context.parent_forloop&.object_id}/#{context.parent_forloop&.index || 'nil'} => chosen=#{pf&.object_id}/#{pf&.index || 'nil'}"
      super
    end
  end
end

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  'group' => '{% render "item" for group.items inherit_forloop %}',
  'item'  => 'pidx={{ forloop.parentloop.index }} idx={{ forloop.index }};',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
