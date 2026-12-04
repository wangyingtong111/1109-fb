(function(program, execJS) { execJS(program) })(function() {
  return eval(#{encode_source(source)});
}, function(program) {
  #{json2_source}
  #{type_encoder_source}
  var output, print = function(string) {
    WScript.Echo(string);
  };
  try {
    result = program();
    if (ExecJSTypeEncoder.enabled()) {
      try {
        print(JSON.stringify(['ok', ExecJSTypeEncoder.encode(result)]));
      } catch (err) {
        print(JSON.stringify(['err', err.name + ': ' + err.message, err.stack]));
      }
    } else if (typeof result == 'undefined' && result !== null) {
      print('["ok"]');
    } else {
      try {
        print(JSON.stringify(['ok', result]));
      } catch (err) {
        print(JSON.stringify(['err', err.name + ': ' + err.message, err.stack]));
      }
    }
  } catch (err) {
    print(JSON.stringify(['err', err.name + ': ' + err.message, err.stack]));
  }
});
