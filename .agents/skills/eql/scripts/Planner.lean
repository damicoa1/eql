import Lean.Elab.Command
import Lean.Elab.Term
import Std

open Lean Meta Elab

/- Read only the elaborated proposition. The Python verifier checks the generated
   lemmas and the complete proof separately in fresh environments importing Std. -/
namespace EqlPlan

def node (e : Expr) (rule : String) (children : Array Json := #[]) (arity : Nat := 0) :
    MetaM Json := do
  let goal ← withOptions (fun o => o.setBool `pp.numericTypes true) do
    pure ((← ppExpr e).pretty 100000)
  return Json.mkObj [("goal", toJson goal), ("rule", toJson rule),
                     ("arity", toJson arity), ("children", toJson children)]

def inductionPlan (e : Expr) : MetaM Json := do
  let .forallE name dom body .default := e.consumeMData | return ← node e "search"
  if dom.isConstOf ``Nat then
    let base := body.instantiate1 (mkNatLit 0)
    let step ← withLocalDeclD name dom fun n => do
      let ih := body.instantiate1 n
      let next := body.instantiate1 (mkApp (mkConst ``Nat.succ) n)
      mkForallFVars #[n] (← mkArrow ih next)
    return ← node e "nat" #[← node base "search", ← node step "search"]
  if dom.isAppOfArity ``List 1 then
    let elem := dom.appArg!
    -- Keep the element type in the printed proposition even if the only list is [].
    let base ← withLocalDeclD name dom fun xs => do
      let nil ← mkAppOptM ``List.nil #[some elem]
      mkForallFVars #[xs] (← mkArrow (← mkEq xs nil) (body.instantiate1 xs))
    let step ← withLocalDeclD `item elem fun hd => withLocalDeclD name dom fun tl => do
      let ih := body.instantiate1 tl
      let next := body.instantiate1 (← mkAppM ``List.cons #[hd, tl])
      mkForallFVars #[hd, tl] (← mkArrow ih next)
    return ← node e "list" #[← node base "search", ← node step "search"]
  if dom.isConstOf ``Int then
    let parts ← withLocalDeclD name dom fun x => do
      let zero ← mkAppM ``Int.ofNat #[mkNatLit 0]
      let test ← mkAppM ``LE.le #[zero, x]
      let part := fun h => do mkForallFVars #[x] (← mkArrow h (body.instantiate1 x))
      pure #[← node (← part test) "search", ← node (← part (mkNot test)) "search"]
    return ← node e "sign" parts
  node e "search"

def split (e : Expr) (root : Bool) (depth : Nat) : MetaM Json := do
  match depth with
  | 0 => throwError "decomposition exceeds the depth limit"
  | d + 1 =>
    forallTelescope e fun xs body => do
      let body := body.consumeMData
      let pair := fun rule (a b : Expr) => do
        let l ← split (← mkForallFVars xs a) false d
        let r ← split (← mkForallFVars xs b) false d
        node e rule #[l, r] xs.size
      if let some (a,b) := body.and? then
        return ← pair "and" a b
      if let some (a,b) := body.iff? then
        return ← pair "iff" (← mkArrow a b) (← mkArrow b a)
      if let some p := body.not? then
        if p.isAppOfArity ``Or 2 then
          return ← pair "not_or" (mkNot p.appFn!.appArg!) (mkNot p.appArg!)
      if root then inductionPlan e else node e "search"

elab "eqlPlan " input:str : command => do
  let .ok stx := Parser.runParserCategory (← getEnv) `term input.getString
    | throwError "expected a Lean proposition"
  Command.liftTermElabM do
    let e ← Term.elabTermEnsuringType stx (mkSort .zero)
    Term.synthesizeSyntheticMVarsNoPostponing
    let e ← instantiateMVars e
    if e.hasMVar then throwError "supply a closed proposition with explicit types"
    logInfo (← split e true 6).compress

end EqlPlan
