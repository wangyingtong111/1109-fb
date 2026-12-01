$LOAD_PATH.unshift("lib")
require "mail"

class OneShot
  def initialize(d); @d=d; @r=false; end
  attr_reader :read_count
  def read; raise "consumed" if @r; @r=true; @read_count=1; @d; end
end
one = OneShot.new("shared-payload")
m = Mail.new
m.attachments["a1.bin"] = { content: one }
m.attachments["a2.bin"] = { content: one }
m.encoded
puts "a1 decoded=#{m.attachments[0].decoded.inspect}"
puts "a2 decoded=#{m.attachments[1].decoded.inspect}"
puts "a1 raw=#{m.attachments[0].body.raw_source.inspect}"
puts "a2 raw=#{m.attachments[1].body.raw_source.inspect}"
