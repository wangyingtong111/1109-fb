$LOAD_PATH.unshift("lib")
require "mail"
def fixture(*p); File.join("spec/fixtures", *p); end
def read_raw(*p); File.open(fixture(*p), "rb", &:read); end
png = read_raw("attachments", "test.png")
m = Mail.new
m.attachments["test.png"] = { content: png }
%w[test.pdf test.gif test.jpg test.zip].each { |f| m.attachments[f] = read_raw("attachments", f) }
puts "before: #{m.attachments.map(&:filename).inspect}"
m2 = Mail.new(m.encoded)
puts "after:  #{m2.attachments.map(&:filename).inspect}"
