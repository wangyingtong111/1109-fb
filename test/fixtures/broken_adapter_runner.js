// Test adapter whose result channel is disconnected: it writes a truncated,
// unparseable payload. The reader must surface a precise error rather than
// reuse any previously observed value.
var fs = require("fs");

(function() {
  var resultPath = process.env.EXECJS_RESULT_PATH;

  console.log("working on it");
  fs.writeFileSync(resultPath, '["ok", 7');
  process.exit(0);
})();
