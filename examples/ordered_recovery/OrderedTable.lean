namespace OrderedTable

def Sorted : List Nat → Prop
  | [] => True
  | [_] => True
  | a :: b :: rest => a ≤ b ∧ Sorted (b :: rest)

def insertOrdered (x : Nat) : List Nat → List Nat
  | [] => [x]
  | y :: ys =>
    if x ≤ y then x :: y :: ys
    else y :: insertOrdered x ys

theorem insert_sorted_goal (x : Nat) (xs : List Nat) (h : Sorted xs) :
    Sorted (insertOrdered x xs) := by
  sorry

theorem insert_length_goal (x : Nat) (xs : List Nat) :
    (insertOrdered x xs).length = xs.length + 1 := by
  sorry

end OrderedTable
