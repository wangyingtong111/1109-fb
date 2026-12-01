$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

class DebugIO < StringIO
  def read(*args)
    puts "READ in Part init path:"
    caller.first(10).each { |c| puts "  #{c}" }
    super
  end
end

m = Mail.new
m.attachments["r.bin"] = { content: DebugIO.new("x") }
