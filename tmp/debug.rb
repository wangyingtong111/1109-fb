$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

class DebugIO < StringIO
  def read(*args)
    puts "READ called"
    caller.first(5).each { |c| puts "  #{c}" }
    super
  end
end

sio = DebugIO.new("reopen-bytes")
m5 = Mail.new
m5.attachments["r.bin"] = { content: sio }
puts "pos before encode=#{sio.pos}"
out = m5.encoded
puts "pos after encode=#{sio.pos} eof=#{sio.eof?}"
puts "decoded=#{m5.attachments[0].decoded.inspect}"
