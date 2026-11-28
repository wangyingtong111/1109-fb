$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class Render
    # re-open and add logging around partial render by wrapping the lambda body
    def render_tag(context, output)
      template_name = @template_name_expr
      raise ::ArgumentError unless template_name.is_a?(String)
      partial = Liquid::PartialCache.load(template_name, context: context, parse_context: parse_context)
      context_variable_name = @alias_name || template_name.split('/').last
      parent_forloop = inherit_parent_forloop?(context) ? enclosing_forloop(context) : nil
      last_inner_context = nil

      render_partial_func = ->(var, forloop) {
        carried_forloop = forloop || (inherit_parent_forloop?(context) ? parent_forloop : nil)
        inner_context = context.new_isolated_subcontext(parent_forloop: carried_forloop)
        inner_context.template_name = partial.name
        inner_context.partial = true
        inner_context['forloop'] = forloop if forloop
        @attributes.each { |k, v| inner_context[k] = context.evaluate(v) }
        inner_context[context_variable_name] = var unless var.nil?
        if template_name == 'item'
          warn "    before partial render: inner['forloop']=#{inner_context['forloop']&.index || 'nil'} scopes=#{inner_context.scopes.map(&:keys)}"
        end
        partial.render_to_output_buffer(inner_context, output)
        if template_name == 'item'
          warn "    after partial render: inner['forloop']=#{inner_context['forloop']&.index || 'nil'}"
        end
        last_inner_context = inner_context
        forloop&.send(:increment!)
      }

      variable = @variable_name_expr ? context.evaluate(@variable_name_expr) : nil
      if @is_for_loop && variable.respond_to?(:each) && variable.respond_to?(:count)
        forloop = Liquid::ForloopDrop.new(template_name, variable.count, parent_forloop)
        variable.each do |var|
          render_partial_func.call(var, forloop)
          break if last_inner_context&.interrupt? && last_inner_context.pop_interrupt.is_a?(Liquid::BreakInterrupt)
        end
      else
        render_partial_func.call(variable, nil)
      end
      output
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
