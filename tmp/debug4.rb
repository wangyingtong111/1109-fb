$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

reg = Mail::OneShotBodyRegistry.new
sio = StringIO.new("xyz")
w = Mail::AttachmentBody.new(sio, reg, "tok")
puts "wrapper materialized before Part.new: #{w.materialized?}"
p = Mail::Part.new(:body => w, :content_type => "application/octet-stream")
puts "after Part.new wrapper materialized: #{w.materialized?}"
puts "body_raw=#{p.instance_variable_get(:@body_raw).class}"
puts "body.raw_source class=#{p.body.raw_source.class}"
