// Test adapter that exercises the result side channel while still emitting
// ordinary log lines (some of which look exactly like results).
var fs = require("fs");

(function() {
  var resultPath = process.env.EXECJS_RESULT_PATH;

  // Two plain text logs, written first.
  console.log("first log line");
  console.error("second log line");

  // The genuine result, delivered out-of-band.
  fs.writeFileSync(resultPath, JSON.stringify(["ok", 7]));

  // A later diagnostic that has the exact same shape as a result but is only
  // ever log output. It must never be treated as the return value.
  console.log(JSON.stringify(["ok", 9]));
})();
