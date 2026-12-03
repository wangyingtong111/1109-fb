---
title: Add Metadata
---

The [`add_metadata`][add_metadata] plugin allows adding custom metadata to
uploaded files.

```rb
Shrine.plugin :add_metadata
```

## Metadata block

The `Shrine.add_metadata` method allows you to register a block that will get
executed on upload, where you can return custom metadata:

```rb
require "pdf-reader" # https://github.com/yob/pdf-reader

class PdfUploader < Shrine
  add_metadata :page_count do |io|
    reader = PDF::Reader.new(io)
    reader.page_count
  end
end
```

The above will add `page_count` key to the metadata hash, and also create the
`#page_count` reader method on the `Shrine::UploadedFile`.

```rb
uploaded_file.metadata["page_count"] #=> 30
# or
uploaded_file.page_count #=> 30
```

### Skipping nil values

By default, if your block returns `nil` then the `nil` value will be stored into
metadata. If you do not want to store anything when your block returns nil, you
can use the `skip_nil: true` option:

```rb
class PdfUploader < Shrine
  add_metadata :pages, skip_nil: true do |io|
    if is_pdf?(io)
      reader = PDF::Reader.new(io)
      reader.page_count
    else
      # If this is not a PDF, then the pages metadata will not be stored
      nil
    end
  end
end
```

### Multiple values

You can also extract multiple metadata values at once, by using `add_metadata`
without an argument and returning a hash of metadata.

```rb
require "exif" # https://github.com/tonytonyjan/exif

class ImageUploader < Shrine
  add_metadata do |io|
    begin
      data = Exif::Data.new(io)
    rescue Exif::NotReadable # not a valid image
      next {}
    end

    { "date_time"     => data.date_time,
      "flash"         => data.flash,
      "focal_length"  => data.focal_length,
      "exposure_time" => data.exposure_time }
  end
end
```
```rb
uploaded_file.metadata #=>
# {
#   ...
#   "date_time" => "2019:07:20 16:16:08",
#   "flash" => 16,
#   "focal_length" => 26/1,
#   "exposure_time" => 1/500,
# }
```

In this case Shrine won't automatically create reader methods for the extracted
metadata, but you can create them via `Shrine.metadata_method`:

```rb
class ImageUploader < Shrine
  # ...
  metadata_method :date_time, :flash
end
```
```rb
uploaded_file.date_time #=> "2019:07:20 16:16:08"
uploaded_file.flash     #=> 16
```

### Ensuring file

The `io` might not always be a file object, so if you're using an analyzer
which requires the source file to be on disk, you can use `Shrine.with_file` to
ensure you have a file object.

```rb
require "streamio-ffmpeg" # https://github.com/streamio/streamio-ffmpeg

class VideoUploader < Shrine
  add_metadata do |io|
    movie = Shrine.with_file(io) do |file|
      FFMPEG::Movie.new(file.path)
    end

    { "duration"   => movie.duration,
      "bitrate"    => movie.bitrate,
      "resolution" => movie.resolution,
      "frame_rate" => movie.frame_rate }
  end
end
```

### Uploader options

Uploader options are also yielded to the block, you can access them for more
context:

```rb
add_metadata do |io, **options|
  options #=>
  # {
  #   record:   #<Photo>,
  #   name:     :image,
  #   action:   :store,
  #   metadata: { ... },
  #   ...
  # }
end
```

#### Metadata

The `:metadata` option holds metadata that was extracted so far:

```rb
add_metadata :foo do |io, metadata:, **|
  metadata #=>
  # {
  #   "size"      => 239823,
  #   "filename"  => "nature.jpg",
  #   "mime_type" => "image/jpeg"
  # }

  "foo"
end

add_metadata :bar do |io, metadata:, **|
  metadata #=>
  # {
  #   "size"      => 239823,
  #   "filename"  => "nature.jpg",
  #   "mime_type" => "image/jpeg",
  #   "foo"       => "foo"
  # }

  "bar"
end
```

## Updating metadata

If you just wish to add some custom metadata to existing uploads, you can do it
with `UploadedFile#add_metadata` (and write the changes back to the model):

```rb
attacher.file.add_metadata("foo" => "bar")
attacher.write # write changes to the model attribute

attacher.file.metadata #=> { ..., "foo" => "bar" }
```

You can also use the `Attacher#add_metadata` shorthand, which also takes care
of syncing the model:

```rb
attacher.add_metadata("foo" => "bar")

attacher.file.metadata #=> { ..., "foo" => "bar" }
```

## Metadata sources and refresh contracts

Ordinary `add_metadata` and `refresh_metadata!(replace: true)` keep their
original merge/replace behavior. When an application needs to distinguish a
human confirmation, an extractor candidate, an imported value, and an explicit
clear, the plugin also stores a serializable source ledger in
`metadata_provenance`.

Record a confirmed business value before a re-analysis:

```rb
file.confirm_metadata(
  "description",
  "Manually confirmed description",
  source: "manual",
  confirmation_id: "review-confirmation-42",
  confirmation_version: 1
)
```

Apply one extraction round with a per-field contract. Fields owned by
`manual` or `import` keep their current confirmed value; extractor-owned
fields are updated. The receipt records the selected value and every candidate
that was not adopted:

```rb
receipt = file.apply_metadata_refresh(
  { "description" => "Extracted description", "pages" => 12 },
  contract: {
    "description" => { owner: "manual" },
    "pages"       => { owner: "extractor", policy_version: 2 }
  },
  round_id: "extraction-round-7",
  policy_version: 2
)

file["description"] #=> "Manually confirmed description"
file["pages"]       #=> 12

receipt["changed_fields"] #=> ["pages"]
receipt["unadopted"]
#=> [{ "field" => "description",
#      "reason" => "manual_confirmation",
#      "candidate" => { "value" => "Extracted description", ... },
#      "selected" => { "adopted_value" => "Manually confirmed description", ... } }]
```

The unadopted candidate remains available in
`file.metadata_provenance.fields["description"]["candidates"]`. The ledger and
last receipt are included in `UploadedFile#data` and therefore survive JSON
serialization and `Shrine.uploaded_file(JSON.parse(file.to_json))`.

A confirmation can be revoked when the reviewer withdraws it. The next
contract-aware refresh can then adopt the extractor candidate:

```rb
file.revoke_metadata_confirmation("description", confirmation_version: 2, reason: "review_withdrawn")
file.apply_metadata_refresh(
  { "description" => "Extracted description" },
  contract: { "description" => { owner: "extractor" } }
)
file["description"] #=> "Extracted description"
```

Blank text and an explicit clear are separate readings:

```rb
file.blank_metadata("subtitle", "")
file.metadata_blank?("subtitle")       #=> true
file.metadata_reading("subtitle")["blank"] #=> true

file.clear_metadata("notes")
file.metadata.key?("notes")            #=> false
file.metadata_cleared?("notes")        #=> true
file.metadata_reading("notes")["cleared"] #=> true
```

Version boundaries prevent an older extraction result from overwriting a newer
revocation or policy change. Candidates can carry their policy and confirmation
versions, and a save can provide the confirmation snapshot it was based on:

```rb
candidates = {
  "title" => Shrine::MetadataProvenance::Candidate.new(
    "Old title", policy_version: 1, confirmation_version: 1
  ),
  "pages" => Shrine::MetadataProvenance::Candidate.new(12, policy_version: 1)
}

receipt = file.apply_metadata_refresh(
  candidates,
  contract: {
    "title" => { owner: "manual", policy_version: 2 },
    "pages" => { owner: "extractor", policy_version: 2 }
  },
  policy_version: 2,
  expected_versions: { "title" => 1 }
)

receipt["conflicts"]
#=> [{ "field" => "title", "reason" => "stale_confirmation_version", ... },
#    { "field" => "pages", "reason" => "stale_policy_version", ... }]
```

Unrelated fields without a version conflict are still applied in the same
round. Each field decision is stored independently, so one stale field does not
roll back another field's refresh.

After replacing the underlying file, provenance starts empty for the new
attachment unless the application explicitly carries selected business
confirmations across:

```rb
new_file.carry_metadata_from(old_file, fields: ["description"])
# or, after attaching a replacement through an attacher:
attacher.carry_previous_confirmed_metadata!(fields: ["description"])
```

The carried field keeps its original `confirmation_id`, source, and the source
attachment id in `carried_from`, so an archived JSON readback can still identify
which confirmation produced the business value.

The `refresh_metadata` plugin can run registered extractors through this contract
with `provenance: true`; omitting it keeps the historical merge behavior, and
`refresh_metadata!(replace: true)` still replaces the metadata hash as before.

```rb
attacher.refresh_metadata!(
  provenance: true,
  contract: { "description" => { owner: "manual" }, "pages" => { owner: "extractor" } },
  round_id: "refresh-7"
)
attacher.file.metadata_refresh_receipt
```

[add_metadata]: https://github.com/shrinerb/shrine/blob/master/lib/shrine/plugins/add_metadata.rb
