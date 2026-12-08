Lemma pair (n m : nat) (H : n = m) : n + n = m + m.
Proof.
  rewrite H.
  reflexivity.
Qed.
