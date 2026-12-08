Lemma pair (a b : nat) (Hab : a = b) : a + a = b + b.
Proof.
  rewrite Hab.
  reflexivity.
Qed.
