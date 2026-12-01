$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

m = Mail.new
m.attachments["doc.txt"] = { content: "old", mime_type: "text/plain" }
att = m.attachments[0]
puts "string case body_raw=#{att.instance_variable_get(:@body_raw).class}"
puts "string case body.raw_source=#{att.body.raw_source.class}"

m2 = Mail.new
m2.attachments["r.bin"] = { content: StringIO.new("x") }
att2 = m2.attachments[0]
puts "stream case body_raw=#{att2.instance_variable_get(:@body_raw).class}"
