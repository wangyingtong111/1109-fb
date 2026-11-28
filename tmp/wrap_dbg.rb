$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class Render
    alias_method :orig_inherit_parent_forloop?, :inherit_parent_forloop?
    def inherit_parent_forloop?(context)
      result = orig_inherit_parent_forloop?(context)
      fl = context['forloop']
      warn "inherit?=#{result} forloop_in_context=#{fl.class}(idx=#{fl&.index rescue 'nil'}) is_for=#{@is_for_loop}"
      result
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
