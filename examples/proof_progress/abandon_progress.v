(**
 * [give_up] moves the first existence side condition into Coq's
 * [given_up] set.  The declaration can only be saved with [Admitted], so
 * the caller-visible conclusion must differ from a retrievable shelf goal.
 *)

Lemma exists_abandoned_side_goal : exists n : nat, 0 < n /\ n = n.
Proof.
  exists 1.
  split.
  - give_up.
  - reflexivity.
Admitted.
