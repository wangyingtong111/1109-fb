(**
 * A small existence proof whose witness equation is temporarily put on
 * Coq's shelf.  The Python verifier captures an active conjunction goal,
 * the empty-active/one-shelved stop after the second branch is closed, and
 * the ready-to-Qed stop after retrieving and solving the shelf obligation.
 *)

Lemma exists_deferred_witness : exists n : nat, 0 < n /\ n = n.
Proof.
  exists 1.
  split.
  - shelve.
  - reflexivity.
  Unshelve.
  repeat constructor.
Qed.

(** A second, ordinary declaration kept in the same checked sample. *)
Lemma exists_progress_checkpoint_ready : True.
Proof.
  exact I.
Qed.
