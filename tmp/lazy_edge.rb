$LOAD_PATH.unshift("lib")
require "mail"
$fail = 0
def check(l, c); puts "#{c ? "PASS" : "FAIL"}: #{l}"; $fail += 1 unless c; end

# empty string body
m = Mail.new; m.body = ""
check("empty string body", m.body.empty?)

# whitespace-only body is normalized to empty by Mail::Body#initialize (pre-existing)
m = Mail.new; m.body = "   "
check("whitespace body normalized empty (existing behavior)", m.body.decoded == "")

# array body
m = Mail.new; m.body = ["a", "b"]
check("array body joined", m.body.decoded == "ab")

# nil body
m = Mail.new; m.body = "x"; m.body = nil
check("nil body", m.body.empty?)

# numeric-ish object responding to empty?
obj = Object.new
def obj.empty?; true; end
def obj.to_s; ""; end
m = Mail.new; m.body = obj
check("empty object body", m.body.empty?)

puts($fail.zero? ? "BODY_LAZY EDGE PASS" : "#{$fail} FAIL")
