// Opt-in, type-preserving encoder used when the caller asks for types to be
// retained. It never rewrites ordinary user data in place: the original value
// is mirrored into a JSON-safe `value` tree while every position that loses
// information in plain JSON gets a matching entry in a parallel `types` tree.
//
// The parallel tree is what keeps an ordinary object that happens to carry a
// `type` field looking like ordinary data: type information is carried out of
// band rather than by wrapping values in tagged envelopes.
//
// Positions that the current runtime cannot represent (functions, symbols,
// cycles) raise an error whose message contains the JSON path of the value so
// the failure can be located in the result.
(function (global) {
  var FLAG = "__execjs_preserve_types__";
  var MARK_KEY = "__execjs_typed__";

  function isArray(value) {
    return Object.prototype.toString.call(value) === "[object Array]";
  }

  var ownKeys = Object.keys || function (object) {
    var result = [];
    for (var name in object) {
      if (Object.prototype.hasOwnProperty.call(object, name)) {
        result.push(name);
      }
    }
    return result;
  };

  function joinPath(path, segment) {
    if (path === "$") {
      return "$" + segment;
    }
    return path + segment;
  }

  function unsupported(value, path) {
    var name;
    try {
      name = Object.prototype.toString.call(value);
    } catch (e) {
      name = typeof value;
    }
    var error = new TypeError(
      "ExecJS cannot preserve a value of type " + name + " at " + path
    );
    error.execjs_path = path;
    return error;
  }

  function encode(value, path, seen) {
    var t = typeof value;

    if (value === null) {
      return { value: null, type: null };
    }

    if (t === "undefined") {
      return { value: null, type: "undefined" };
    }

    if (t === "bigint") {
      return { value: value.toString(), type: "bigint" };
    }

    if (t === "number" || t === "string" || t === "boolean") {
      return { value: value, type: null };
    }

    if (t === "function" || t === "symbol") {
      throw unsupported(value, path);
    }

    var alreadySeen = false;
    for (var s = 0; s < seen.length; s++) {
      if (seen[s] === value) {
        alreadySeen = true;
        break;
      }
    }
    if (alreadySeen) {
      throw unsupported(value, path);
    }
    seen.push(value);

    if (isArray(value)) {
      var encodedArray = [];
      var arrayTypes = [];
      for (var i = 0; i < value.length; i++) {
        var itemPath = joinPath(path, "[" + i + "]");
        if (Object.prototype.hasOwnProperty.call(value, i)) {
          var encoded = encode(value[i], itemPath, seen);
          encodedArray.push(encoded.value);
          arrayTypes.push(encoded.type);
        } else {
          // An explicit empty slot stays distinct from an actual null and
          // keeps its original index in the mirrored array.
          encodedArray.push(null);
          arrayTypes.push("hole");
        }
      }
      seen.pop();
      return { value: encodedArray, type: arrayTypes };
    }

    if (t === "object") {
      var encodedObject = {};
      var objectTypes = {};
      var keys = ownKeys(value);
      for (var k = 0; k < keys.length; k++) {
        var key = keys[k];
        var keyPath = joinPath(path, "." + key);
        var encodedMember = encode(value[key], keyPath, seen);
        encodedObject[key] = encodedMember.value;
        if (encodedMember.type !== null) {
          objectTypes[key] = encodedMember.type;
        }
      }
      seen.pop();
      return { value: encodedObject, type: objectTypes };
    }

    throw unsupported(value, path);
  }

  function encodeTopLevel(result) {
    var root = encode(result, "$", []);
    var payload = {};
    // The marker *value* is a per-invocation nonce chosen by Ruby, so ordinary
    // user data that happens to use the same key cannot forge a typed envelope.
    payload[MARK_KEY] = global.__execjs_typed_nonce__;
    payload.value = root.value;
    payload.types = root.type;
    return payload;
  }

  global.ExecJSTypeEncoder = {
    FLAG: FLAG,
    MARK_KEY: MARK_KEY,
    enabled: function () {
      return global[FLAG] === true;
    },
    encode: function (result) {
      return encodeTopLevel(result);
    }
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
