$LOAD_PATH.unshift("lib")
require "mail"
m = Mail.new
m.body = "   "
puts "decoded=#{m.body.decoded.inspect}"
puts "body raw=#{m.body.raw_source.inspect}"
puts "length=#{m.body.decoded.length}"
