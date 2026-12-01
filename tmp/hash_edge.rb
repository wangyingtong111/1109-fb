$LOAD_PATH.unshift("lib")
require "mail"
$fail = 0
def check(l, c); puts "#{c ? "PASS" : "FAIL"}: #{l}"; $fail += 1 unless c; end

# filename + data: data wins, file is not read into content
path = File.expand_path("tmp/fix/sample.txt")
Dir.mkdir("tmp/fix") unless Dir.exist?("tmp/fix")
File.binwrite(path, "file-bytes") unless File.exist?(path)
desc = { filename: path, data: "inline-data" }
m = Mail.new; m.attachments["x"] = desc
check("data wins over filename", m.attachments[0].decoded == "inline-data")
check("desc not mutated", desc == { filename: path, data: "inline-data" })

# filename + content: content wins, file not read
desc2 = { filename: path, content: "explicit-content" }
m2 = Mail.new; m2.attachments["x"] = desc2
check("content wins over filename", m2.attachments[0].decoded == "explicit-content")

# unknown keys pass through to Part
desc3 = { content: "z", content_id: "<abc@123>" }
m3 = Mail.new; m3.attachments["x"] = desc3
check("content_id passthrough", m3.attachments[0].content_id == "<abc@123>")
check("desc3 intact", desc3 == { content: "z", content_id: "<abc@123>" })

puts($fail.zero? ? "HASH EDGE PASS" : "#{$fail} FAIL")
