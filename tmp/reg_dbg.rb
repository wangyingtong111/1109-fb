$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'
r = Liquid::Registers.new(a: 1)
r[:b] = 2
sub = Liquid::Registers.new(r)
puts "sub[:a]=#{sub[:a]} sub[:b]=#{sub[:b]}"
sub[:b] = 3
puts "after sub write, parent[:b]=#{r[:b]} sub[:b]=#{sub[:b]}"
sub[:c] = 9
puts "parent key c?=#{r.key?(:c)} sub key c?=#{sub.key?(:c)}"
