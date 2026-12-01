$LOAD_PATH.unshift("lib")
require "mail"

m4 = Mail.new
m4.attachments["x.png"] = { content: "hello", encoding: "base64", mime_type: "image/png" }
att = m4.attachments[0]
puts "header cte=#{att[:content_transfer_encoding].inspect}"
m4.encoded
puts "after encode cte=#{att.content_transfer_encoding.inspect}"
puts "body.encoding=#{att.body.encoding.inspect}"
puts att.encoded
