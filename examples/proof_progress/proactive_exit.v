(**
 * This short theorem is the proactive-exit fixture.  The CoqPyt driver
 * advances only to the active goal and then closes the LSP session without
 * executing [reflexivity] or [Qed].
 *)

Lemma proactive_exit_short : 2 + 2 = 4.
Proof.
  intros.
  reflexivity.
Qed.
