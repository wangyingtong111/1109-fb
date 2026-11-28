$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class Render
    def render_tag(context, output)
      template_name = @template_name_expr
      raise ::ArgumentError unless template_name.is_a?(String)
      partial = Liquid::PartialCache.load(template_name, context: context, parse_context: parse_context)
      variable = @variable_name_expr ? context.evaluate(@variable_name_expr) : nil
      if template_name == 'item'
        warn "ITEM variable=#{variable.inspect} each=#{variable.respond_to?(:each)} count=#{variable.respond_to?(:count) ? variable.count : 'n/a'}"
      end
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
  'item'  => 'IDX=[{{ forloop.index }}]',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
