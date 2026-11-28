$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

# Wrap partial render to inspect the inner context the item partial sees
module Liquid
  class Render
    alias_method :orig_rpf_lambda_owner, :render_tag
    def render_tag(context, output)
      orig_rpf_lambda_owner(context, output)
    end
  end
end

# Simpler: instrument ForloopDrop methods
module Liquid
  class ForloopDrop
    def index
      @index + 1
    end
  end
end

# Direct unit-level check of isolated subcontext forloop visibility
ctx = Liquid::Context.build(static_environments: {})
ctx['forloop'] = Liquid::ForloopDrop.new('outer', 1, nil)
sub = ctx.new_isolated_subcontext(parent_forloop: ctx['forloop'])
sub['forloop'] = Liquid::ForloopDrop.new('inner', 1, ctx['forloop'])
puts "sub['forloop'].index=#{sub['forloop'].index} parent=#{sub['forloop'].parentloop&.index} carried=#{sub.parent_forloop&.index}"
