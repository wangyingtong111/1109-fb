(function(program, execJS) { execJS(program) })(function() { #{source}
}, function(program) {
  #{type_encoder_source}
  var output;
  try {
    result = program();
    if (ExecJSTypeEncoder.enabled()) {
      try {
        print(JSON.stringify(['ok', ExecJSTypeEncoder.encode(result)]));
      } catch (err) {
        print(JSON.stringify(['err', '' + err, err.stack]));
      }
    } else if (typeof result == 'undefined' && result !== null) {
      print('["ok"]');
    } else {
      try {
        print(JSON.stringify(['ok', result]));
      } catch (err) {
        print(JSON.stringify(['err', '' + err, err.stack]));
      }
    }
  } catch (err) {
    print(JSON.stringify(['err', '' + err, err.stack]));
  }
});
