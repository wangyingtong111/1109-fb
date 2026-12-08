Lemma pair (n m : nat) (H : m = n) : n + n = m + m.
Proof.
  rewrite <- H.
  reflexivity.
Qed.
