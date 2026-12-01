$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

h = { content: "old", mime_type: "text/plain" }.freeze
mail = Mail.new
begin
  mail.attachments["a.txt"] = h
  puts "frozen hash OK, source intact: #{h.inspect}"
rescue => e
  puts "frozen hash ERROR: #{e.class}: #{e.message}"
end

h2 = { content: "old", mime_type: "text/plain" }
m1 = Mail.new
m1.attachments["a.txt"] = h2
puts "after use, h2 mutated: #{h2.inspect}"

io = StringIO.new("stream-bytes")
m2 = Mail.new
m2.attachments["b.bin"] = { content: io }
begin
  out = m2.encoded
  puts "stream encoded OK, length=#{out.length}, io pos=#{io.pos}, eof=#{io.eof?}"
  puts "decoded: #{m2.attachments[0].decoded.inspect}"
rescue => e
  puts "stream ERROR: #{e.class}: #{e.message}"
  puts e.backtrace.first(8)
end
