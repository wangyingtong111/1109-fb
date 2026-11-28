$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class Render
      alias_method :orig_enclosing, :enclosing_forloop
      def enclosing_forloop(context)
        r = orig_enclosing(context)
        warn "  enclosing_forloop -> idx=#{r&.index || 'NIL'} (scope_fl=#{context['forloop']&.index || 'nil'}, parent_fl=#{context.parent_forloop&.index || 'nil'})"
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
  'item'  => '{{ forloop.parentloop.index }}.{{ forloop.index }} ',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
