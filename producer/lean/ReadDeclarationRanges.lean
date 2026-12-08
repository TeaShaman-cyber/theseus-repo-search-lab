module
public import Lean
public section
open Lean

namespace Theseus

/-- Producer research: direct registered ranges in an already loaded, trusted
    environment. The caller pins the source revision, module files and toolchain.
    Unlike findDeclarationRanges?, do not inherit ranges or use builtin fallbacks.
    None means a known owned kernel declaration has no registered range. -/
def directDeclarationRange [Monad m] [MonadEnv m] (owner name : Name) :
    m (Except String (Option DeclarationRanges)) := do
  let env ← getEnv
  let some idx := env.const2ModIdx[name]? | return .error s!"unknown declaration: {name}"
  let some actual := env.header.moduleNames[idx.toNat]? | return .error "invalid module index"
  unless actual == owner && (env.find? name).isSome do
    return .error s!"not a kernel declaration owned by {owner}: {name}"
  return .ok (← findDeclarationRangesCore? name)

end Theseus
