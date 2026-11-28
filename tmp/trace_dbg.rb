$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class Render
    def render_tag(context, output)
      template_name = @template_name_expr
      raise ::ArgumentError unless template_name.is_a?(String)
      partial = Liquid::PartialCache.load(template_name, context: context, parse_context: parse_context)
      context_variable_name = @alias_name || template_name.split('/').last
      pf = inherit_parent_forloop?(context) ? context['forloop'] : nil
      warn "RENDER #{template_name} inherit=#{!@inherit_forloop_expr.nil?} parent_forloop=#{pf&.index || 'NIL'}(#{pf&.class})"
      super(context, output)
    end
  end
end

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  'group' => '{% render "item" for group.items inherit_forloop %}',
  'item'  => '{{ forloop.parentloop.index }}.{{ forloop.index }} ',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
