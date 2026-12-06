// Test adapter that delivers the result, keeps doing legitimate work and is
// still alive when the value has been written. The receipt's process status
// must describe the process only after it actually exits.
var fs = require("fs");

(function() {
  var resultPath = process.env.EXECJS_RESULT_PATH;

  console.log("before result");
  fs.writeFileSync(resultPath, JSON.stringify(["ok", 7]));

  var deadline = Date.now() + 300;
  while (Date.now() < deadline) {
    // busy work: the process deliberately stays running after the result.
  }

  console.log("after result");
  process.exit(0);
})();
