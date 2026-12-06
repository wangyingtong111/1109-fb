var fs = require("fs");

// Debug adapter. It behaves like the ordinary runner but delivers the result
// through the dedicated EXECJS_RESULT_PATH channel instead of stdout, so the
// program's own stdout/stderr output stays available verbatim as logs.
//
// When no result path is provided it falls back to printing the result as the
// single line of stdout, exactly like a legacy one-line adapter.
(function(program, execJS) { execJS(program) })(function(global, process, module, exports, require, console, setTimeout, setInterval, clearTimeout, clearInterval, setImmediate, clearImmediate) { #{source}
}, function(program) {
  var resultPath = process.env.EXECJS_RESULT_PATH;

  var deliver = function(envelope) {
    var payload = JSON.stringify(envelope);
    if (resultPath) {
      fs.writeFileSync(resultPath, payload);
    } else {
      console.log(payload);
    }
  };

  try {
    var result = program(
      global, process, module, exports, require, console,
      setTimeout, setInterval, clearTimeout, clearInterval,
      setImmediate, clearImmediate
    );

    if (typeof result == "undefined" && result !== null) {
      deliver(["ok"]);
    } else {
      try {
        deliver(["ok", result]);
      } catch (err) {
        deliver(["err", "" + err, err.stack]);
      }
    }
  } catch (err) {
    deliver(["err", "" + err, err.stack]);
  } finally {
    process.exit(0);
  }
});
