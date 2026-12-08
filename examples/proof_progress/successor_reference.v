(**
 * Independent [coqc] check: this successor references the completed lemma
 * from [exists_progress.v].  The verification driver compiles the two files
 * separately with [coqc], not through coq-lsp/CoqPyt.
 *)

From ProofProgress Require Import exists_progress.

Lemma successor_uses_deferred_witness : exists n : nat, 0 < n /\ n = n.
Proof.
  exact exists_deferred_witness.
Qed.
