namespace Sample

namespace Addition
theorem zeroLeft (n : Nat) : 0 + n = n := by
  induction n with
  | zero => rfl
  | succ n ih => exact congrArg Nat.succ ih

theorem succLeft (m n : Nat) : m.succ + n = (m + n).succ := by
  induction n with
  | zero => rfl
  | succ n ih => exact congrArg Nat.succ ih

theorem commute (m n : Nat) : m + n = n + m := by
  induction n with
  | zero => exact (zeroLeft m).symm
  | succ n ih => exact (congrArg Nat.succ ih).trans (succLeft n m).symm

theorem associate (a b c : Nat) : a + b + c = a + (b + c) := by
  induction c with
  | zero => rfl
  | succ n ih => exact congrArg Nat.succ ih

theorem swap (a b c : Nat) : a + (b + c) = b + (a + c) :=
  (associate a b c).symm.trans
    ((congrArg (· + c) (commute a b)).trans (associate b a c))
end Addition

namespace Double
def twice (n : Nat) := n + n

theorem distribute (a b : Nat) : twice (a + b) = twice a + twice b :=
  (Addition.associate a b (a + b)).trans
    ((congrArg (a + ·) (Addition.swap b a b)).trans (Addition.associate a a (b + b)).symm)

theorem symmetric (a b : Nat) : twice (a + b) = twice (b + a) :=
  congrArg twice (Addition.commute a b)

theorem reverseSum (a b : Nat) : twice (a + b) = twice b + twice a :=
  (symmetric a b).trans (distribute b a)
end Double

theorem main (a b : Nat) :
    Double.twice (a + b) = Double.twice b + Double.twice a ∧ b + a = a + b :=
  ⟨Double.reverseSum a b, Addition.commute b a⟩
end Sample
