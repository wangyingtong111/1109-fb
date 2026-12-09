import RingIndex
import RingCandidate

/-!
Runtime case driver for the 160 adjacent-boundary checks.

The checker pipes TSV lines `id\tn\ti\td` on standard input. For every line
the driver constructs the legal `Fin n` index (only valid ranges are
accepted), evaluates the REAL Lean definitions `ringAdvance` /
`ringRetreat` and the naive natural-number decomposition, and prints one
`REC` record. Proof certification is handled separately by
`AxiomCheck.lean`.
-/

def parseNat (text : String) : Nat :=
  text.toNat?.getD 0

def renderRecord (cid : String) (n i d fwd back naive : Nat) (ok : Bool) :
    String :=
  "REC\t" ++ cid ++ "\t" ++ toString n ++ "\t" ++ toString i ++ "\t" ++
    toString d ++ "\t" ++ toString fwd ++ "\t" ++ toString back ++ "\t" ++
    toString naive ++ "\t" ++ (if ok then "1" else "0")

def processCaseLine (line : String) : IO Unit := do
    if line.isEmpty then
      return
    let parts := line.splitOn "\t"
    if parts.length < 4 then
      IO.println s!"BAD\t{line}"
      return
    let cid := parts[0]!
    let n := parseNat parts[1]!
    let i := parseNat parts[2]!
    let d := parseNat parts[3]!
    if h : i < n then
      let start : Fin n := ⟨i, h⟩
      let moved := ringAdvance n start d
      let returned := ringRetreat n moved d
      let ok : Bool := returned == start
      let naive := naiveNatBack moved.val d
      IO.println (renderRecord cid n i d moved.val returned.val naive ok)
    else
      IO.println s!"BAD\t{cid}\tn={n}\ti={i}"

def main (args : List String) : IO Unit := do
  let casesPath : String := match args with
    | path :: _ => path
    | [] => ".build/ring_cases.tsv"
  let content ← IO.FS.readFile casesPath
  for line in content.splitOn "\n" do
    processCaseLine line
