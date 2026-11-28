$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class Render
    alias_method :orig_render_tag, :render_tag
    def render_tag(context, output)
      result = orig_render_tag(context, output)
      if @template_name_expr == "item"
        # re-derive what a fresh inner context for the first iteration looks like
      end
      result
    end
  end
end

# Reproduce exactly: isolated context, set forloop AFTER build (like render does)
ctx = Liquid::Context.build(static_environments: {})
sub = ctx.new_isolated_subcontext
fl = Liquid::ForloopDrop.new('item', 1, nil)
sub['forloop'] = fl
puts "after set: sub['forloop']=#{sub['forloop'].class} idx=#{sub['forloop'].index}"
puts "scopes=#{sub.scopes.inspect[0,120]}"
