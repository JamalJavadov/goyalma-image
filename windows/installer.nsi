; GöyAlma Image — Windows installer (NSIS 3, Unicode, per-user; only the Microsoft VC++ runtime asks for admin)
Unicode true
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 64

!define APPNAME "GöyAlma Image"
!define APPKEY "GoyAlmaImage"
!define PUBLISHER "GöyAlma"
!define WEBSITE "https://www.itsgoyalma.com"
; VERSION, STAGE, OUTFILE, LANGDIR come from the build script (-D)

Name "${APPNAME}"
Caption "${APPNAME} ${VERSION}"
BrandingText "GöyAlma · itsgoyalma.com"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\GoyAlma Image"
InstallDirRegKey HKCU "Software\${APPKEY}" "InstallDir"
RequestExecutionLevel user
ShowInstDetails hide
ShowUninstDetails hide

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1068 "ProductName" "${APPNAME}"
VIAddVersionKey /LANG=1068 "CompanyName" "${PUBLISHER}"
VIAddVersionKey /LANG=1068 "FileDescription" "${APPNAME} quraşdırması"
VIAddVersionKey /LANG=1068 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1068 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1068 "LegalCopyright" "© 2026 GöyAlma"

!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"

!define MUI_ICON "${STAGE}\goyalma-image.ico"
!define MUI_UNICON "${STAGE}\goyalma-image.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${STAGE}\nsis-welcome.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${STAGE}\nsis-welcome.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP "${STAGE}\nsis-header.bmp"
!define MUI_HEADERIMAGE_UNBITMAP "${STAGE}\nsis-header.bmp"
!define MUI_ABORTWARNING
!define MUI_UNABORTWARNING

; An update installs over the previous version: program files are replaced, while the downloaded model, settings and
; the measured speed in %LOCALAPPDATA%\GoyAlma Image are kept (nothing is downloaded again).
Var OldVersion
Var WelcomeTitle
Var WelcomeText
Var FinishText
!define MUI_WELCOMEPAGE_TITLE "$WelcomeTitle"
!define MUI_WELCOMEPAGE_TEXT "$WelcomeText"
!insertmacro MUI_PAGE_WELCOME
!define MUI_LICENSEPAGE_BUTTON "&İrəli >"
!define MUI_LICENSEPAGE_TEXT_BOTTOM "Davam etmək üçün «İrəli» düyməsini sıxın."
!insertmacro MUI_PAGE_LICENSE "${STAGE}\notice.txt"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "GöyAlma Image quraşdırıldı"
!define MUI_FINISHPAGE_TEXT "$FinishText"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "GöyAlma Image-i indi aç"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_FINISHPAGE_LINK "www.itsgoyalma.com"
!define MUI_FINISHPAGE_LINK_LOCATION "${WEBSITE}"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGEEX "${LANGDIR}" "Azerbaijani"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "GöyAlma Image 64-bit Windows (x64) tələb edir."
    Abort
  ${EndIf}
  ReadRegStr $OldVersion HKCU "Software\${APPKEY}" "Version"
  ${If} $OldVersion != ""
  ${AndIf} ${FileExists} "$INSTDIR\app\launch.pyw"
    StrCpy $WelcomeTitle "GöyAlma Image yenilənir"
    StrCpy $WelcomeText "Kompüterinizdə GöyAlma Image $OldVersion var. Bu quraşdırma onu ${VERSION} versiyasına yeniləyəcək.$\r$\n$\r$\nYüklənmiş şəkil modeli, parametrləriniz və çəkdiyiniz şəkillər saxlanılır — heç nə yenidən yüklənməyəcək və köhnə versiyanı silməyə ehtiyac yoxdur.$\r$\n$\r$\n$_CLICK"
    StrCpy $FinishText "GöyAlma Image ${VERSION} versiyasına yeniləndi."
  ${Else}
    StrCpy $WelcomeTitle "GöyAlma Image-ə xoş gəlmisiniz"
    StrCpy $WelcomeText "İstədiyiniz şəkli ingilis dilində təsvir edin, proqram onu öz kompüterinizdə, internetsiz çəksin.$\r$\n$\r$\nQuraşdırma bir neçə saniyə çəkir. Proqramı ilk dəfə açanda o, şəkil modelini (təxminən 6–9 GB) özü yükləyəcək — bunun üçün bir dəfə internet lazımdır.$\r$\n$\r$\n$_CLICK"
    StrCpy $FinishText "Proqram «Start» menyusunda və iş masasında «GöyAlma Image» adı ilə yerləşir.$\r$\n$\r$\nİlk açılışda şəkil modeli avtomatik yüklənəcək. Bağlantınız kəsilsə, növbəti açılışda qaldığı yerdən davam edəcək. Sonda proqram ilk şəkli çəkir, kompüterinizin sürətini ölçür və sizin üçün ən uyğun rejimi seçir."
  ${EndIf}
FunctionEnd

; The engines need the Microsoft Visual C++ 2015-2022 x64 runtime (MSVCP140.dll); fresh Windows does not have it.
; Sets $0 to 1 when it must be installed.
Function NeedVCRedist
  StrCpy $0 0
  ${DisableX64FSRedirection}
  IfFileExists "$WINDIR\System32\msvcp140.dll" 0 missing
  IfFileExists "$WINDIR\System32\vcruntime140_1.dll" 0 missing
  ${EnableX64FSRedirection}
  SetRegView 64
  ReadRegDWORD $1 HKLM "SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" "Installed"
  ReadRegDWORD $2 HKLM "SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" "Minor"
  SetRegView lastused
  ${If} $1 <> 1
  ${OrIf} $2 < 40
    StrCpy $0 1
  ${EndIf}
  Return
  missing:
  ${EnableX64FSRedirection}
  StrCpy $0 1
FunctionEnd

Function InstallVCRedist
  Call NeedVCRedist
  ${If} $0 == 1
    DetailPrint "Microsoft Visual C++ Runtime quraşdırılır…"
    ExecWait '"$INSTDIR\redist\vc_redist.x64.exe" /install /passive /norestart' $3
    DetailPrint "Microsoft Visual C++ Runtime: kod $3"
    Call NeedVCRedist
    ${If} $0 == 1
    ${AndIf} $3 <> 3010
    ${AndIf} $3 <> 1641
      MessageBox MB_ICONEXCLAMATION|MB_OK "Microsoft Visual C++ Runtime quraşdırılmadı (kod $3).$\r$\n$\r$\nŞəkil mühərriki onsuz işləmir. Proqram ilk açılışda onu yenidən quraşdırmağa cəhd edəcək — açılan Windows pəncərəsində icazə verin."
    ${EndIf}
  ${EndIf}
FunctionEnd

Function LaunchApp
  Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\app\launch.pyw"'
FunctionEnd

Function CloseRunning
  IfFileExists "$INSTDIR\python\pythonw.exe" 0 done
    nsExec::Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\app\launch.pyw" --quit'
    Pop $0
    Sleep 1500
  done:
FunctionEnd

Function un.CloseRunning
  IfFileExists "$INSTDIR\python\pythonw.exe" 0 done
    nsExec::Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\app\launch.pyw" --quit'
    Pop $0
    Sleep 1500
  done:
FunctionEnd

Section "GöyAlma Image" SecMain
  SectionIn RO
  Call CloseRunning
  ; replace program files on update; the downloaded model lives in %LOCALAPPDATA%\GoyAlma Image
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\engine"
  SetOutPath "$INSTDIR"
  File "${STAGE}\goyalma-image.ico"
  SetOutPath "$INSTDIR\python"
  File /r "${STAGE}\python\*.*"
  SetOutPath "$INSTDIR\app"
  File /r "${STAGE}\app\*.*"
  SetOutPath "$INSTDIR\engine"
  File /r "${STAGE}\engine\*.*"
  SetOutPath "$INSTDIR\redist"
  File "${STAGE}\redist\vc_redist.x64.exe"
  SetOutPath "$INSTDIR"
  Call InstallVCRedist

  WriteUninstaller "$INSTDIR\Uninstall GoyAlma Image.exe"
  CreateShortCut "$SMPROGRAMS\GöyAlma Image.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\launch.pyw"' "$INSTDIR\goyalma-image.ico" 0 SW_SHOWNORMAL "" "Mətndən şəkil, öz kompüterinizdə"
  CreateShortCut "$DESKTOP\GöyAlma Image.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\launch.pyw"' "$INSTDIR\goyalma-image.ico" 0 SW_SHOWNORMAL "" "Mətndən şəkil, öz kompüterinizdə"

  WriteRegStr HKCU "Software\${APPKEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\${APPKEY}" "Version" "${VERSION}"
  !define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPKEY}"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\goyalma-image.ico"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNKEY}" "URLInfoAbout" "${WEBSITE}"
  WriteRegStr HKCU "${UNKEY}" "HelpLink" "${WEBSITE}"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall GoyAlma Image.exe"'
  WriteRegStr HKCU "${UNKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall GoyAlma Image.exe" /S'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" "$0"
SectionEnd

Section "Uninstall"
  Call un.CloseRunning
  Delete "$SMPROGRAMS\GöyAlma Image.lnk"
  Delete "$DESKTOP\GöyAlma Image.lnk"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\redist"
  RMDir /r "$INSTDIR\engine"
  Delete "$INSTDIR\goyalma-image.ico"
  Delete "$INSTDIR\Uninstall GoyAlma Image.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPKEY}"
  DeleteRegKey HKCU "Software\${APPKEY}"
  IfSilent keep
  MessageBox MB_YESNO|MB_ICONQUESTION "Yüklənmiş şəkil modeli də silinsin? (təxminən 6–9 GB)$\r$\n$\r$\nÇəkdiyiniz şəkillər «Sənədlər\GoyAlma Image» qovluğunda qalır." IDNO keep
    RMDir /r "$LOCALAPPDATA\GoyAlma Image"
  keep:
SectionEnd
