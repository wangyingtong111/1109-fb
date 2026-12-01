$LOAD_PATH.unshift("lib")
require "mail"

class OneShot
  def initialize(d); @d=d; @r=false; end
  def read; raise "consumed" if @r; @r=true; @d; end
end
one = OneShot.new("p")
m = Mail.new
puts "message registry=#{m.one_shot_body_registry.object_id}"
pl = m.parts
puts "parts list registry after m.parts=#{pl.one_shot_body_registry.object_id}"
al = m.attachments
puts "attachments list registry=#{al.instance_variable_get(:@one_shot_registry).object_id}"
m.attachments["a1.bin"] = { content: one }
w1 = m.attachments[0].body.raw_source
puts "w1 registry=#{w1.instance_variable_get(:@registry).object_id}"
m.attachments["a2.bin"] = { content: one }
w2 = m.attachments[1].body.raw_source
puts "w2 registry=#{w2.instance_variable_get(:@registry).object_id}"
