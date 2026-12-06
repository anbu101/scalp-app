; >>> NSIS_KILL_BACKEND_20261206 BEGIN <<<
; The old backend (scalp-backend.exe) keeps its .pyd/.dll files open, so the
; installer cannot overwrite them ("Error opening file for writing: ..._asyncio.pyd").
; Stop it (and the app, which would restart it) before any file is copied.
; /T also ends child processes. Errors are ignored: not running is the normal case.
!macro SCALP_KILL_RUNNING
  nsExec::Exec 'taskkill /F /T /IM scalp-backend.exe'
  Pop $0
  nsExec::Exec 'taskkill /F /T /IM Scalp.exe'
  Pop $0
  ; let Windows release the file locks
  Sleep 2500
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro SCALP_KILL_RUNNING
!macroend

!macro NSIS_HOOK_POSTINSTALL
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro SCALP_KILL_RUNNING
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
!macroend
; >>> NSIS_KILL_BACKEND_20261206 END <<<
