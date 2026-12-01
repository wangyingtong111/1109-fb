$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"
$fail = 0
def check(l, c); puts "#{c ? "PASS" : "FAIL"}: #{l}"; $fail += 1 unless c; end

# Inline stream attachment
sio = StringIO.new("inline-bytes")
m = Mail.new
m.attachments.inline["i.bin"] = { content: sio }
m.encoded
check("inline stream disposition", m.attachments[0].content_disposition.start_with?("inline"))
check("inline stream content", m.attachments[0].decoded == "inline-bytes")

# Nested part with attachment
m = Mail.new do
  from "a@a.com"; to "b@b.com"; subject "nested"
  part :content_type => "multipart/mixed" do |p|
    p.attachments["n.bin"] = { content: StringIO.new("nested-bytes") }
  end
end
out = m.encoded
m2 = Mail.new(out)
check("nested attachment present", m2.attachments.any? { |a| a.filename == "n.bin" })
check("nested attachment content", m2.attachments["n.bin"].decoded == "nested-bytes")

# Part.new directly with a string body still works (no wrapper)
p = Mail::Part.new(:content_type => "text/plain", :body => "direct")
check("direct part body", p.decoded == "direct")

# Empty stream
es = StringIO.new("")
m = Mail.new; m.attachments["e.bin"] = { content: es }
out = m.encoded
check("empty stream does not crash", m.attachments[0].decoded == "")

# Callable returning a stream
provider = proc { StringIO.new("from-callable-stream") }
m = Mail.new; m.attachments["c.bin"] = { content: provider }
m.encoded
check("callable returning stream", m.attachments[0].decoded == "from-callable-stream")

# Reusable template with stream across two mails: each reads independently (reopenable)
s = StringIO.new("template-stream")
t = { content: s, mime_type: "application/octet-stream" }
a = Mail.new; a.attachments["t.bin"] = t
b = Mail.new; b.attachments["t.bin"] = t
a.encoded; b.encoded
check("reused reopenable stream A", a.attachments[0].decoded == "template-stream")
check("reused reopenable stream B", b.attachments[0].decoded == "template-stream")

puts($fail.zero? ? "EDGE PASS" : "#{$fail} FAIL")
exit($fail.zero? ? 0 : 1)
