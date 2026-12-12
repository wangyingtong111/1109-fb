import Lake

open Lake DSL

package windowCertificates where
  version := v!"0.1.0"

@[default_target]
lean_lib WindowCertificates where
  globs := #[.one `WindowCertificates]

lean_lib WindowCertificatesCheck where
  globs := #[.one `WindowCertificatesCheck]
