$LOAD_PATH.unshift("lib")
require "mail"

# frozen literal string source
s = "binary-\xFF".dup.force_encoding(Encoding::BINARY)
m = Mail.new
m.attachments["b.bin"] = { content: s }
puts "decoded encoding=#{m.attachments[0].decoded.encoding}"
puts "decoded=#{m.attachments[0].decoded.inspect}"

# frozen string source
fs = "frozen-text".freeze
m2 = Mail.new
m2.attachments["f.txt"] = { content: fs }
puts "frozen decoded=#{m2.attachments[0].decoded.inspect}"
puts "source unchanged=#{fs.inspect}"

# verify wrapper dup
w = Mail::AttachmentBody.new("abc")
d = w.dup
puts "dup class=#{d.class} value=#{d.decoded.inspect} separate=#{!d.equal?(w)}"
