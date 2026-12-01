$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

m = Mail.new
m.attachments["r.bin"] = { content: StringIO.new("x") }
att = m.attachments[0]
puts "body class=#{att.body.class}"
puts "body_raw=#{att.instance_variable_get(:@body_raw).class}"
rs = att.body.raw_source
puts "raw_source class=#{rs.class}"
puts "raw_source=#{rs.inspect}"
