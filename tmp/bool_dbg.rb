$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'
expr = Liquid::Expression.parse("false")
puts "false => #{expr.inspect} eval=#{Liquid::Context.build.evaluate(expr).inspect}"
expr2 = Liquid::Expression.parse("true")
puts "true => #{Liquid::Context.build.evaluate(expr2).inspect}"
