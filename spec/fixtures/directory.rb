class Directory
  attr_accessor :id, :name, :parent, :children, :attachments

  def initialize(id:, name:)
    @id = id
    @name = name
    @children = []
    @attachments = []
  end
end

class Attachment
  attr_accessor :id, :label, :directory

  def initialize(id:, label:, directory:)
    @id = id
    @label = label
    @directory = directory
  end
end

class DirectorySerializer
  include JSONAPI::Serializer

  set_type :directory
  attributes :name

  has_many :children, serializer: :directory do |object|
    object.children
  end

  belongs_to :parent, serializer: :directory do |object|
    object.parent
  end

  has_many :attachments, serializer: :attachment do |object|
    object.attachments
  end
end

class AttachmentSerializer
  include JSONAPI::Serializer

  set_type :attachment
  attributes :label

  belongs_to :directory, serializer: :directory do |object|
    object.directory
  end
end
