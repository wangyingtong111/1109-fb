$LOAD_PATH.unshift("lib")
require "mail"

# Simulate the original String body path
m = Mail::Part.new(:content_type => "image/png", :content_transfer_encoding => "base64", :body => "hello")
puts "body class=#{m.body.raw_source.class}"
puts "body.encoding before ready=#{m.body.encoding}"
m.ready_to_send!
puts "cte after ready=#{m.content_transfer_encoding}"
puts "body.encoding after=#{m.body.encoding}"
