# frozen_string_literal: true

class Shrine
  module Plugins
    # Documentation can be found on https://shrinerb.com/docs/plugins/refresh_metadata
    module RefreshMetadata
      module AttacherMethods
        def refresh_metadata!(**)
          file!.refresh_metadata!(**context, **)
          set(file) # trigger model write
        end
      end

      module FileMethods
        def refresh_metadata!(replace: false, provenance: false, contract: nil, round_id: nil,
                              policy_version: nil, current_policy_version: nil,
                              expected_versions: nil, candidate_versions: nil, at: nil, **options)
          return open do
            refresh_metadata!(
              replace:, provenance:, contract:, round_id:, policy_version:,
              current_policy_version:, expected_versions:, candidate_versions:, at:, **options
            )
          end unless opened?

          refreshed_metadata = uploader.send(:get_metadata, self, metadata: true, **options)

          if replace
            @metadata = refreshed_metadata
          elsif provenance && respond_to?(:apply_metadata_refresh)
            apply_metadata_refresh(
              refreshed_metadata,
              contract:,
              round_id:,
              policy_version:,
              current_policy_version:,
              expected_versions:,
              candidate_versions:,
              at:
            )
          else
            @metadata = @metadata.merge(refreshed_metadata)
          end
        end
      end
    end

    register_plugin(:refresh_metadata, RefreshMetadata)
  end
end
