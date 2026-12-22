import Std

theorem threeSquares : ¬ (∀ n : Int, 0 < n → ∃ a b c : Int, a^2 + b^2 + c^2 = n) := by
  intro universal
  obtain ⟨a, b, c, eq⟩ := universal 7 (by decide)
  have squares : ∀ n : Int, n^2 % 8 = 0 ∨ n^2 % 8 = 1 ∨ n^2 % 8 = 4 := by
    intro n
    rw [Int.pow_succ, Int.pow_one, Int.mul_emod]
    have h : n % 8 = 0 ∨ n % 8 = 1 ∨ n % 8 = 2 ∨ n % 8 = 3 ∨
        n % 8 = 4 ∨ n % 8 = 5 ∨ n % 8 = 6 ∨ n % 8 = 7 := by omega
    rcases h with h|h|h|h|h|h|h|h <;> rw [h] <;> decide
  have ha := squares a
  have hb := squares b
  have hc := squares c
  omega
