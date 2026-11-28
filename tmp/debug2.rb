# frozen_string_literal: true

$LOAD_PATH.unshift(File.expand_path('../lib', __dir__))
require 'liquid'

array = [1, 2, 3, 4, 5, 6, 7, 8, 9, 0]
markup = '{%for i in array limit:3 %}{{i}}{%endfor%}|' \
         '{%for i in array offset:continue limit:3 %}{{i}}{%endfor%}|' \
         '{%for i in array offset:continue limit:3 %}{{i}}{%endfor%}'
t = Liquid::Template.parse(markup)
ctx = Liquid::Context.build(static_environments: { 'array' => array })

module Liquid
  class For
    alias_method :orig_continue_window, :continue_window
    def continue_window(state)
      warn "continue_window state=#{state.inspect} -> #{orig_continue_window(state).inspect}"
      orig_continue_window(state)
    end

    alias_method :orig_record_iterations, :record_iterations
    def record_iterations(context, window_from, window_length, iterations)
      warn "record from=#{window_from} len=#{window_length} iter=#{iterations}"
      orig_record_iterations(context, window_from, window_length, iterations)
    end
  end
end

puts t.render(ctx).inspect
puts "register: #{ctx.registers[:for].inspect}"
