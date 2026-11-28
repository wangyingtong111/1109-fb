$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

# Inspect what context['forloop'] resolves to inside a for block
class SpyTag < Liquid::Tag
  def render(context)
    fl = context['forloop']
    stack = context.registers[:for_stack]
    "lookup=#{fl.class.name}/#{fl&.index || 'nil'} stack_top=#{stack&.last&.class.name}/#{stack&.last&.index || 'nil'}"
  end
end
Liquid::Template.register_tag('spy', SpyTag)
puts Liquid::Template.parse('{% for x in (1..2) %}{% spy %}{% endfor %}').render!
