$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class Render
    def enclosing_forloop(context)
      r = context['forloop'] || context.parent_forloop
      warn "  enclosing on #{@template_name_expr}: scope=#{context['forloop']&.index || 'nil'} carried=#{context.parent_forloop&.index || 'nil'} => #{r&.index || 'NIL'}"
      r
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
