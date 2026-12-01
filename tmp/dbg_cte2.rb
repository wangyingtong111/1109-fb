$LOAD_PATH.unshift("lib")
require "mail"
class S; def initialize(d);@d=d;end; def read;@d;end; end
m = Mail.new
m.attachments["r1.dat"] = { content: S.new("receipt-bytes"), mime_type: "application/octet-stream" }
m.encoded
puts "cte=#{m.attachments[0].content_transfer_encoding.inspect}"
puts "mime=#{m.attachments[0].mime_type.inspect}"
