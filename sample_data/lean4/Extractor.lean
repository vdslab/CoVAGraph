import Lean

open Lean

/-- Follow the constants actually present in proof bodies, excluding type-only references. -/
def extract (env : Environment) (root : Name) (depth : Nat) : IO Json := do
  unless (env.find? root).any (·.isTheorem) do
    throw <| IO.userError s!"Unknown theorem: {root}"
  let mut seen : NameSet := {}
  let mut pending := #[root]
  let mut rows := #[]
  for _ in [:depth + 1] do
    let mut next := #[]
    for name in pending do
      if seen.contains name then continue
      seen := seen.insert name
      let some (.thmInfo info) := env.find? name | continue
      let refs := info.value.getUsedConstants.filter fun n =>
        (env.find? n).any (·.isTheorem)
      next := next ++ refs
      let modName := (env.getModuleIdxFor? name).map fun i => env.header.moduleNames[i.toNat]!
      rows := rows.push <| Json.mkObj [
        ("name", toJson name.toString), ("references", toJson (refs.map Name.toString)),
        ("module", toJson (modName.getD .anonymous).toString)]
    pending := next
  return .arr rows

def main (args : List String) : IO Unit := do
  let [modName, root, depth] := args | throw <| IO.userError "Expected module theorem depth"
  let some d := depth.toNat? | throw <| IO.userError "Expected natural depth"
  initSearchPath (← findSysroot)
  let env ← importModules #[{module := modName.toName}] {}
  IO.println (← extract env root.toName d).compress
