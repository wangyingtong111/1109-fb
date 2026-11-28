$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'
# What does parse_expression return for the string "false" captured by regex?
e1 = Liquid::Expression.parse("false")
puts "bare false => #{e1.inspect}"
e2 = Liquid::Expression.parse(" true")
puts "spaced true => #{e2.inspect}"
# The regex TagAttributes captures value via QuotedFragment which keeps "false" as bare token
m = "inherit_forloop: false".match(Liquid::TagAttributes)
puts "captured=#{m[2].inspect}"
e3 = Liquid::Expression.parse(m[2])
puts "parsed captured => #{e3.inspect} eval=#{Liquid::Context.build.evaluate(e3).inspect}"
