import LeanSVM.Compiler.Driver
open Lean LeanSVM.Compiler
def main : IO Unit := do
  initSearchPath (← findSysroot)
  let env ← importModules #[{ module := `Peer }] {}
  let tasks := [("refund-lean-checked", `Peer.refundChecked), ("refund-lean-proved", `Peer.refundProved),
                ("move-lean-checked", `Peer.moveChecked), ("move-lean-proved", `Peer.moveProved)]
  for (file, name) in tasks do
    match compileEntrypoint env name with
    | .error e => throw (IO.userError e)
    | .ok r => IO.FS.writeBinFile ("evidence/" ++ file ++ ".so") r.elfBytes
