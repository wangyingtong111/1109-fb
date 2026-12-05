# Getting Started

This guide explains how to use `protocol-websocket` for implementing a websocket client and server.

## Installation

Add the gem to your project:

~~~ bash
$ bundle add protocol-websocket
~~~

## Core Concepts

`protocol-websocket` has several core concepts:

- A {ruby Protocol::WebSocket::Frame} is the base class which is used to represent protocol-specific structured frames.
- A {ruby Protocol::WebSocket::Framer} wraps an underlying {ruby Async::IO::Stream} for reading and writing binary data into structured frames.
- A {ruby Protocol::WebSocket::Connection} wraps a framer and implements for implementing connection specific interactions like reading and writing text.
- A {ruby Protocol::WebSocket::Message} is a higher-level abstraction for reading and writing messages.

## Bi-directional Communication

We can create a small bi-directional WebSocket client server:

~~~ ruby
require 'protocol/websocket'
require 'protocol/websocket/connection'
require 'socket'

sockets = Socket.pair(Socket::PF_UNIX, Socket::SOCK_STREAM)

client = Protocol::WebSocket::Connection.new(Protocol::WebSocket::Framer.new(sockets.first))
server = Protocol::WebSocket::Connection.new(Protocol::WebSocket::Framer.new(sockets.last))

client.send_text("Hello World")
server.read
# #<Protocol::WebSocket::TextMessage:0x000000011d2338e0 @buffer="Hello World">

client.send_binary("Hello World")
server.read
#<Protocol::WebSocket::BinaryMessage:0x000000011d371db0 @buffer="Hello World">
~~~

## Messages

We can also use the {ruby Protocol::WebSocket::Message} class to read and write messages:

~~~ ruby
require 'protocol/websocket'
require 'protocol/websocket/connection'
require 'socket'

sockets = Socket.pair(Socket::PF_UNIX, Socket::SOCK_STREAM)

client = Protocol::WebSocket::Connection.new(Protocol::WebSocket::Framer.new(sockets.first))
server = Protocol::WebSocket::Connection.new(Protocol::WebSocket::Framer.new(sockets.last))

# Encode a value using JSON:
message = Protocol::WebSocket::TextMessage.generate({hello: "world"})

client.write(message)
server.read.to_h
# {:hello=>"world"}
~~~

### Text Messages

Text messages contain UTF-8 encoded text. Invalid UTF-8 sequences will result in errors. Text messages are useful for sending structured data like JSON.

### Binary Messages

Binary messages contain arbitrary binary data. They can be used to send any kind of data. Binary messages are useful for sending files or other binary data, like images or video.

## Streaming Messages

While {ruby Protocol::WebSocket::Connection#read} buffers frames until a complete message is received, you can use {ruby Protocol::WebSocket::Connection#read_stream} to process a large message incrementally, as its frames arrive over the wire:

~~~ ruby
stream = server.read_stream

stream.text? # or stream.binary?

stream.each do |fragment|
	# Process each fragment as it arrives...
end
~~~

Text fragments are guaranteed to consist of complete characters: if a frame boundary falls in the middle of a multi-byte UTF-8 sequence, the partial bytes are held back and prepended to the next fragment. Note that WebSocket continuation frame boundaries do not necessarily align with application-level text boundaries.

If you don't want to receive the rest of the message, use {ruby Protocol::WebSocket::Stream#skip!} to discard the remaining frames and resume reading at the next message boundary:

~~~ ruby
stream = server.read_stream

if stream.read == "unexpected prefix"
	stream.skip!
end

server.read # Read the next message.
~~~
