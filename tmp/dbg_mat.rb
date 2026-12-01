$LOAD_PATH.unshift("lib")
require "mail"

class OneShot
  def initialize(d); @d=d; @r=false; end
  def read; puts "  stream.read"; raise "consumed" if @r; @r=true; @d; end
end

Mail::OneShotBodyRegistry.class_eval do
  alias_method :orig_materialize, :materialize
  def materialize(source)
    r = reading_for(source)
    puts "materialize called; snapshot_before=#{r[:snapshot].inspect}"
    result = orig_materialize(source)
    puts "materialize returned=#{result.inspect} snapshot_after=#{r[:snapshot].inspect}"
    result
  end
end

one = OneShot.new("shared-payload")
m = Mail.new
m.attachments["a1.bin"] = { content: one }
m.attachments["a2.bin"] = { content: one }
puts "-- encoding"
m.encoded
puts "a1=#{m.attachments[0].decoded.inspect} a2=#{m.attachments[1].decoded.inspect}"
