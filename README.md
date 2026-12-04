ExecJS
======

ExecJS lets you run JavaScript code from Ruby. It automatically picks
the best runtime available to evaluate your JavaScript program, then
returns the result to you as a Ruby object.

ExecJS supports these runtimes:

* [therubyrhino](https://github.com/cowboyd/therubyrhino) - Mozilla
  Rhino embedded within JRuby
* [Duktape.rb](https://github.com/judofyr/duktape.rb) - Duktape JavaScript interpreter
* [Node.js](http://nodejs.org/)
* [Bun.sh](https://bun.sh) - JavaScript runtime & toolkit designed for speed
* Apple JavaScriptCore - Included with Mac OS X
* [Microsoft Windows Script Host](http://msdn.microsoft.com/en-us/library/9bbdkx3k.aspx) (JScript)
* [Google V8](http://code.google.com/p/v8/)
* [mini_racer](https://github.com/rubyjs/mini_racer) - Google V8
  embedded within Ruby
* [GraalVM JavaScript](https://www.graalvm.org/javascript/) - used on TruffleRuby

A short example:

``` ruby
require "execjs"
ExecJS.eval "'red yellow blue'.split(' ')"
# => ["red", "yellow", "blue"]
```

A longer example, demonstrating how to invoke the CoffeeScript compiler:

``` ruby
require "execjs"
require "net/http"
source = Net::HTTP.get(URI("https://coffeescript.org/browser-compiler-legacy/coffeescript.js"))

context = ExecJS.compile(source)
context.call("CoffeeScript.compile", "square = (x) -> x * x", bare: true)
# => "var square;\nsquare = function(x) {\n  return x * x;\n};"
```

# Forcing a specific runtime

If you'd like to use a specific runtime rather than the autodetected one, you can assign `ExecJS.runtime`:

```ruby
ExecJS.runtime = ExecJS::Runtimes::Node
```

Alternatively, you can define it via the `EXECJS_RUNTIME` environment variable:

```bash
EXECJS_RUNTIME=Node ruby ...
```

You can find the list of possible runtimes in [`lib/execjs/runtimes.rb`](https://github.com/rails/execjs/blob/master/lib/execjs/runtimes.rb).

# Installation

```
$ gem install execjs
```

# Preserving JavaScript types

By default results are read back as plain JSON, so values that JSON cannot
represent are folded together: a JavaScript `BigInt` and the same-looking
string both arrive as a Ruby `String`, an empty array slot and an explicit
`null` both become `nil`, and a key holding `undefined` disappears.

Pass `preserve_types: true` to keep those distinctions. It is strictly
opt-in — ordinary `eval`, `exec` and `call` results keep their existing
shape. Call arguments are still sent as plain JSON.

```ruby
result = ExecJS.eval(
  "[9007199254740993n, '9007199254740993', , null, { a: undefined }]",
  preserve_types: true
)

result[0].class # => Integer (a real Ruby big integer)
result[1].class # => String  (the identical-looking text stays a string)
result[2]       # => ExecJS::HOLE (an empty slot, index preserved)
result[3]       # => nil (an explicit null, distinct from a hole)
result[4].key?("a")        # => true (the key really was present)
result[4]["a"]             # => ExecJS::UNDEFINED
```

Type information travels out of band in a parallel structure, so a plain
object that happens to define its own `type` field is returned as ordinary
data and never confused with a type marker.

Values the current runtime cannot represent (functions, symbols, circular
references) raise `ExecJS::EncodingError`. The error's `path` is the JSON
path of the offending value (for example `$[1]` or `$.a.b`), and the original
JavaScript message and stack are retained.

Type preservation is supported by the external (subprocess) runtimes such as
Node, Bun, JavaScriptCore, SpiderMonkey, V8 and JScript. Embedded runtimes
(MiniRacer, Duktape, Rhino, Graal.js) raise an explicit error when asked for
it because their bridge has no channel for the extra type information.

# FAQ

**Why can't I use CommonJS `require()` inside ExecJS?**

ExecJS provides the lowest common denominator interface to any JavaScript runtime.
Use ExecJS when it doesn't matter which JavaScript interpreter your code runs
in. If you want to access the Node API, you should check another library like
[commonjs.rb](https://github.com/cowboyd/commonjs.rb) designed to provide a
consistent interface.

**Why can't I use `setTimeout`?**

For similar reasons as modules, not all runtimes guarantee a full JavaScript
event loop. So `setTimeout`, `setInterval` and other timers are not defined.

**Why can't I use ES5 features?**

Some runtimes like Node will implement many of the latest ES5 features. However
older stock runtimes like JSC on OSX and JScript on Windows may not. You should
only count on ES3 features being available. Prefer feature checking these APIs
rather than hard coding support for specific runtimes.

**Can ExecJS be used to sandbox scripts?**

No, ExecJS shouldn't be used for any security related sandboxing. Since runtimes
are automatically detected, each runtime has different sandboxing properties.
You shouldn't use `ExecJS.eval` on any inputs you wouldn't feel comfortable Ruby
`eval()`ing.

## Contributing to ExecJS

ExecJS is the work of dozens of contributors. You're encouraged to submit pull requests, propose
features and discuss issues.

See [CONTRIBUTING](CONTRIBUTING.md).

## License
ExecJS is released under the [MIT License](MIT-LICENSE).
