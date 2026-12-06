module
public import Lean
public section
open Lean

namespace Theseus

/-- Producer research: direct registered ranges in an already loaded, trusted
    environment. The caller pins the source revision, module files and toolchain.
    Unlike findDeclarationRanges?, do not inherit ranges or use builtin fallbacks.
    None means a known owned kernel declaration has no registered range. -/
def directDeclarationRange (env : Environment) (owner name : Name) : Except String (Option DeclarationRanges) := do
  let some idx := env.const2ModIdx[name]? | throw s!"unknown declaration: {name}"
  let some actual := env.header.moduleNames[idx.toNat]? | throw "invalid module index"
  unless actual == owner && (env.find? name).isSome do
    throw s!"not a kernel declaration owned by {owner}: {name}"
  pure (declRangeExt.find? (level := .exported) env name <|>
    declRangeExt.find? (level := .server) env name)

end Theseus
