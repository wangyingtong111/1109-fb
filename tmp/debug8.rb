$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

m = Mail.new
m.attachments["r.bin"] = { content: StringIO.new("xyz") }
att = m.attachments[0]
puts "body_raw=#{att.instance_variable_get(:@body_raw).class}"
puts "body.raw_source=#{att.body.raw_source.class}"
puts "body.raw_source materialized=#{att.body.raw_source.respond_to?(:materialized?) ? att.body.raw_source.materialized? : "n/a"}"
