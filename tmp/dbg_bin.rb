$LOAD_PATH.unshift("lib")
require "mail"
bin = "\xFF\xFE\x00".dup.force_encoding(Encoding::UTF_8)
puts "input valid_encoding=#{bin.valid_encoding?}"
m = Mail.new
m.attachments["b.bin"] = bin
att = m.attachments[0]
w = att.body.raw_source
puts "raw_source class=#{w.class}"
puts "raw encoding=#{w.encoding} valid=#{w.valid_encoding?} inspect=#{w.inspect}"
puts "cte=#{att.content_transfer_encoding}"
