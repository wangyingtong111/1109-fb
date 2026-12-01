$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"
$fail = 0
def check(label, cond); puts "#{cond ? "PASS" : "FAIL"}: #{label}"; $fail += 1 unless cond; end

# Body basics
b = Mail::Body.new("hello")
check("body to_s", b.decoded == "hello")
check("body default encoding 7bit", b.encoding == "7bit")
b2 = Mail::Body.new("\xFF\xFE".dup.force_encoding(Encoding::BINARY))
check("binary default 8bit", b2.encoding == "8bit")
check("body empty", Mail::Body.new("").empty?)
check("body include", Mail::Body.new("hello world").include?("world"))
check("body match", !Mail::Body.new("abc").match(/b/).nil?)

# Body with multipart
m = Mail.new do
  from "a@a.com"; to "b@b.com"; subject "s"
  text_part { body "text" }
  html_part { body "<p>html</p>" }
end
out = m.encoded
check("multipart/alternative", m.mime_type == "multipart/alternative")
m2 = Mail.new(out)
check("alt text round trip", m2.text_part.decoded == "text")
check("alt html round trip", m2.html_part.decoded == "<p>html</p>")

# attachment round trip binary preservation
png = File.open("spec/fixtures/attachments/test.png", "rb", &:read)
m = Mail.new do
  from "a@a.com"; to "b@b.com"; subject "att"
  attachments["test.png"] = { :content => png }
end
out = m.encoded
m3 = Mail.new(out)
check("attachment binary round trip", m3.attachments[0].decoded == png.dup.force_encoding(Encoding::BINARY))
check("attachment CTE base64", m3.attachments[0].content_transfer_encoding == "base64")

# stream attachment round trip
sio = StringIO.new("stream-content")
m = Mail.new
m.attachments["s.txt"] = { :content => sio, :mime_type => "text/plain" }
out = m.encoded
m4 = Mail.new(out)
check("stream attachment round trip", m4.attachments[0].decoded == "stream-content")

# body= nil resets
m = Mail.new; m.body = "x"; m.body = nil
check("nil body reset", m.body.empty?)

puts($fail.zero? ? "BODY/PART REGRESSION PASS" : "#{$fail} FAIL")
exit($fail.zero? ? 0 : 1)

