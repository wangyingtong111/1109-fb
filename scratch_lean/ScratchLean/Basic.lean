import Lean
import Lean.Server.FileWorker
import Lean.Util.CollectAxioms

open Lean
open Lean Server

theorem list_id (xs : List Nat) : xs ++ [] = xs := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp [List.append, ih]

partial def exprJson : Expr → Json
  | .bvar i => Json.mkObj [("bvar", toJson i)]
  | .fvar id => Json.mkObj [("fvar", toJson (toString id.name))]
  | .mvar id => Json.mkObj [("mvar", toJson (toString id.name))]
  | .sort l => Json.mkObj [("sort", toJson (toString (repr l)))]
  | .const n ls =>
    Json.mkObj [
      ("const", toJson (toString n)),
      ("levels", toJson (ls.map (fun l => toString (repr l))))
    ]
  | .app f a => Json.mkObj [("app", Json.arr #[exprJson f, exprJson a])]
  | .lam _ ty b bi =>
    Json.mkObj [("lam", Json.mkObj [
      ("type", exprJson ty), ("body", exprJson b), ("bi", toJson (toString (repr bi)))
    ])]
  | .forallE _ ty b bi =>
    Json.mkObj [("forallE", Json.mkObj [
      ("type", exprJson ty), ("body", exprJson b), ("bi", toJson (toString (repr bi)))
    ])]
  | .letE _ ty v b nd =>
    Json.mkObj [("letE", Json.mkObj [
      ("type", exprJson ty), ("value", exprJson v), ("body", exprJson b),
      ("nondep", toJson nd)
    ])]
  | .lit l => Json.mkObj [("lit", toJson (toString (repr l)))]
  | .mdata _ e => exprJson e
  | .proj tn i s =>
    Json.mkObj [("proj", Json.mkObj [
      ("typeName", toJson (toString tn)), ("idx", toJson i), ("struct", exprJson s)
    ])]

@[server_rpc_method]
def scratchSnapshot (declName : Name) : Server.RequestM (Server.RequestTask Json) :=
  Server.RequestM.pureTask do
    let doc ← Server.RequestM.readDoc
    let (snaps, _) ← doc.cmdSnaps.waitAll |>.wait
    match snaps.getLast? with
    | some snap =>
      Server.RequestM.runCoreM snap do
        let env ← getEnv
        match env.find? declName with
        | none =>
          return Json.mkObj [("found", toJson false), ("name", toJson (toString declName))]
        | some ci =>
          let used := ci.type.getUsedConstants
          let valueUsed := match ci.value? (allowOpaque := true) with
            | some v => v.getUsedConstants
            | none => #[]
          let axioms ← Lean.collectAxioms declName
          let valueJson := match ci.value? (allowOpaque := true) with
            | some v => exprJson v
            | none => Json.null
          return Json.mkObj [
            ("found", toJson true),
            ("name", toJson (toString declName)),
            ("type", exprJson ci.type),
            ("value", valueJson),
            ("usedConstants", toJson (used.toList.map (fun n => toString n))),
            ("valueConstants", toJson (valueUsed.toList.map (fun n => toString n))),
            ("axioms", toJson (axioms.toList.map (fun n => toString n)))
          ]
    | none =>
      return Json.mkObj [("found", toJson false), ("name", toJson (toString declName))]
