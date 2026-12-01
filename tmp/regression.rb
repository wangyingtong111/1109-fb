$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

def fixture(*p); File.join("spec/fixtures", *p); end
def read_raw(*p); File.open(fixture(*p), "rb", &:read); end
def b64(s); Mail::Encodings::Base64.encode(s); end

$failures = 0
def check(label, cond)
  if cond
    puts "PASS: #{label}"
  else
    $failures += 1
    puts "FAIL: #{label}"
  end
end

png = read_raw("attachments", "test.png")
mail = Mail.new

# direct content
mail.attachments["test.png"] = png
check("direct filename", mail.attachments["test.png"].filename == "test.png")
check("direct magic mime", mail.attachments[0].mime_type == "image/png")
decoded = mail.attachments[0].decoded
check("direct decoded binary", decoded.encoding == Encoding::BINARY && decoded == png.dup.force_encoding(Encoding::BINARY))

# hash content
m = Mail.new; m.attachments["test.png"] = { content: png }
check("hash filename", m.attachments[0].filename == "test.png")
check("hash decoded", m.attachments[0].decoded.encoding == Encoding::BINARY)

# override content_type
m = Mail.new; m.attachments["test.png"] = { content: png, content_type: "application/x-gzip" }
check("override content_type", m.attachments[0].content_type == "application/x-gzip")

# override mime_type
m = Mail.new; m.attachments["test.png"] = { content: png, mime_type: "application/x-gzip" }
check("override mime_type", m.attachments[0].mime_type == "application/x-gzip")

# data + mime + transfer
m = Mail.new
m.attachments["invoice.jpg"] = { data: "you smiling", mime_type: "image/x-jpg", transfer_encoding: "base64" }
check("invoice mime", m.attachments[0].mime_type == "image/x-jpg")

# CTE set on ready_to_send
m = Mail.new; m.attachments["test.png"] = { content: png }
m.ready_to_send!
check("ready CTE base64", m.attachments[0].content_transfer_encoding == "base64")

# body base64 encoded
m = Mail.new; m.attachments["test.png"] = { content: png }
m.ready_to_send!
check("body base64", m.attachments[0].encoded.include?(b64(png)))

# pre-encoded with encoding
encoded_data = b64(png)
m = Mail.new; m.attachments["test.png"] = { content: encoded_data, encoding: "base64" }
check("pre-encoded decoded", m.attachments[0].decoded == png.dup.force_encoding(Encoding::BINARY))

# mime + encoding keeps encoding
enc = b64("<foo/>")
m = Mail.new; m.attachments["test.png"] = { mime_type: "text/xml", content: enc, encoding: "base64" }
check("mime+encoding CTE", m.attachments[0].content_transfer_encoding == "base64")
check("mime+encoding decoded", m.attachments[0].decoded == "<foo/>")

# unknown encoding raises
begin
  x = Mail.new
  x.attachments["test.png"] = { content: b64(png), encoding: "weird_encoding" }
  check("unknown encoding raises", false)
rescue RuntimeError => e
  check("unknown encoding raises", e.message.include?("weird_encoding"))
end

# read returns decoded
m = Mail.new; m.attachments["test.png"] = { content: png }
check("read method", m.attachments[0].read.force_encoding(png.encoding) == png)

# single newline before boundary
contents = "I have\ntwo lines with trailing newlines\n\n"
m = Mail.new; m.attachments["text.txt"] = { content: contents }
encoded = m.encoded
regex = /\r\n#{Regexp.escape(contents.gsub(/\n/, "\r\n"))}\r\n--#{m.boundary}--\r\n\Z/
check("single newline boundary", encoded.match?(regex))

# multiple attachments order
mo = Mail.new
%w[test.pdf test.gif test.jpg test.zip].each { |f| mo.attachments[f] = read_raw("attachments", f) }
mo2 = Mail.new(mo.encoded)
check("order preserved round trip", mo2.attachments.map(&:filename) == %w[test.pdf test.gif test.jpg test.zip])

# inline
x = Mail.new
x.attachments["test.pdf"] = read_raw("attachments", "test.pdf")
x.attachments.inline["test.png"] = png
check("inline disposition", x.attachments["test.png"].content_disposition == "inline; filename=test.png")
check("inline? true", x.attachments["test.png"].inline?)

# multipart mixed
m = Mail.new; m.attachments["test.pdf"] = read_raw("attachments", "test.pdf")
m.encoded
check("multipart mixed", m.mime_type == "multipart/mixed")

# non-7bit filename
filename = "f\u00f6\u00f6.b\u00e4r"
m = Mail.new
ok = true
begin
  m.attachments[filename] = read_raw("attachments", "test.pdf")
rescue => e
  ok = false
end
check("non-7bit filename", ok)

# add_file via hash does not mutate
path = fixture("attachments", "test.pdf")
desc = { filename: path }
m = Mail.new; m.add_file(desc)
check("add_file hash not mutated", desc == { filename: path })
check("add_file content", !m.attachments[0].decoded.empty?)

# add_file via path string
m = Mail.new; m.add_file(path)
check("add_file path string", m.attachments["test.pdf"].filename == "test.pdf")

puts($failures.zero? ? "REGRESSION ALL PASS" : "#{$failures} FAILURES")
exit($failures.zero? ? 0 : 1)

