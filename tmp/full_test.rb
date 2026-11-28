# frozen_string_literal: true

Dir.glob(File.expand_path('../test/{integration,unit}/**/*_test.rb', __dir__)).each do |file|
  next if file.include?('expression_test.rb')

  require file
end
