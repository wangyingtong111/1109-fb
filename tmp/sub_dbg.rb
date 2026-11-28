$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

class SpyTag < Liquid::Tag
  def render(context)
    sub = context.new_isolated_subcontext
    parent_lookup = context['forloop']
    parent_stack = context.registers[:for_stack]
    sub_stack = sub.registers[:for_stack]
    "parent_lookup=#{parent_lookup&.index || 'nil'} parent_stack_top=#{parent_stack&.last&.index || 'nil'} sub_stack=#{sub_stack.inspect}"
  end
end
Liquid::Environment.default.register_tag('spy', SpyTag)
puts Liquid::Template.parse('{% for x in (1..2) %}{% spy %}{% endfor %}').render!
