# HTTP::FormData

[![Gem Version](https://badge.fury.io/rb/http-form_data.svg)](http://rubygems.org/gems/http-form_data)
[![Test](https://github.com/httprb/form_data/actions/workflows/test.yml/badge.svg)](https://github.com/httprb/form_data/actions/workflows/test.yml)
[![Lint](https://github.com/httprb/form_data/actions/workflows/lint.yml/badge.svg)](https://github.com/httprb/form_data/actions/workflows/lint.yml)
[![Type Check](https://github.com/httprb/form_data/actions/workflows/typecheck.yml/badge.svg)](https://github.com/httprb/form_data/actions/workflows/typecheck.yml)
[![Mutant](https://github.com/httprb/form_data/actions/workflows/mutant.yml/badge.svg)](https://github.com/httprb/form_data/actions/workflows/mutant.yml)
[![Docs](https://github.com/httprb/form_data/actions/workflows/docs.yml/badge.svg)](https://github.com/httprb/form_data/actions/workflows/docs.yml)
[![Duel](https://raw.githubusercontent.com/httprb/form_data/duel/badge/badge.svg)](https://github.com/httprb/form_data/actions/workflows/perf.yml)

Utility-belt to build form data request bodies.


## Installation

Add this line to your application's Gemfile:

```ruby
gem 'http-form_data'
```

And then execute:

    $ bundle

Or install it yourself as:

    $ gem install http-form_data


## Usage

``` ruby
require "http/form_data"

form = HTTP::FormData.create({
  :username     => "ixti",
  :avatar_file  => HTTP::FormData::File.new("/home/ixti/avatar.png")
})

# Assuming socket is an open socket to some HTTP server
socket << "POST /some-url HTTP/1.1\r\n"
socket << "Host: example.com\r\n"
socket << "Content-Type: #{form.content_type}\r\n"
socket << "Content-Length: #{form.content_length}\r\n"
socket << "\r\n"
socket << form.to_s
```

It's also possible to create a non-file part with Content-Type:

``` ruby
form = HTTP::FormData.create({
  :username     => HTTP::FormData::Part.new('{"a": 1}', content_type: 'application/json'),
  :avatar_file  => HTTP::FormData::File.new("/home/ixti/avatar.png")
})
```

### Attachment ownership and cleanup

A form accepts attachments in two ways:

- Pass a `HTTP::FormData::File` you composed yourself. The form never closes
  it, so the same object can be shared across forms and stays under the
  caller's control. `File#close` still only releases the handle that
  particular `File` opened itself.
- Ask the form to open a path on your behalf with `Multipart#attach`. The
  resulting attachment is owned by the form.

`Multipart#files` lists the attachments the form owns, so you can see what
will be reclaimed before sending. `Multipart#close` closes exactly those
attachments and is idempotent; a second call performs no extra closes. If
building the form fails after an attachment was opened, that attachment is
reclaimed automatically.

``` ruby
shared = HTTP::FormData::File.new("/tmp/shared.png")   # caller owned
form   = HTTP::FormData::Multipart.new(:shared => shared)
upload = form.attach(:report, "/tmp/report.pdf")       # form owned

form.files # => [#<HTTP::FormData::File ... report.pdf>]
form.close # closes report.pdf only; shared.png stays open
form.close # no-op: nothing is closed twice
```

## Supported Ruby Versions

This library aims to support and is [tested against][ci] the following Ruby
versions:

* Ruby 3.2
* Ruby 3.3
* Ruby 3.4
* Ruby 4.0

If something doesn't work on one of these versions, it's a bug.

This library may inadvertently work (or seem to work) on other Ruby versions,
however support will only be provided for the versions listed above.

If you would like this library to support another Ruby version or
implementation, you may volunteer to be a maintainer. Being a maintainer
entails making sure all tests run and pass on that implementation. When
something breaks on your implementation, you will be responsible for providing
patches in a timely fashion. If critical issues for a particular implementation
exist at the time of a major release, support for that Ruby version may be
dropped.


## Contributing

1. Fork it ( https://github.com/httprb/form_data.rb/fork )
2. Create your feature branch (`git checkout -b my-new-feature`)
3. Commit your changes (`git commit -am 'Add some feature'`)
4. Push to the branch (`git push origin my-new-feature`)
5. Create a new Pull Request


## Copyright

Copyright (c) 2015-2026 Alexey V Zapparov.
See [LICENSE.txt][license] for further details.


[ci]:       https://github.com/httprb/form_data/actions
[license]:  https://github.com/httprb/form_data.rb/blob/master/LICENSE.txt
