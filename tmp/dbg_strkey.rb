$LOAD_PATH.unshift("lib")
require "mail"
begin
  m = Mail.new
  m.attachments["x"] = { "content" => "strkey" }
  puts "decoded=#{m.attachments[0].decoded.inspect}"
rescue => e
  puts "#{e.class}: #{e.message}"
  puts e.backtrace.first(4)
end
