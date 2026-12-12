#Requires AutoHotkey v2.0
#SingleInstance Force

; Win+Y anywhere: read the highlighted text aloud with Kokoro (voice am_puck).
;   - nothing playing, text highlighted -> read it
;   - playing                           -> pause
;   - paused, same text or nothing      -> resume
;   - paused, new text highlighted      -> read the new text
; The speech itself is done by the background speaker (speaker/main.py),
; which this script starts if it is not running.

SPEAKER_URL := "http://127.0.0.1:47321"
SPEAKER_CMD := '"' A_ScriptDir '\.venv\Scripts\pythonw.exe" -m speaker.main'

global gBusy := false
global gLastLaunch := 0

if !SpeakerRunning()
    StartSpeaker()

#y:: OnHotkey()

OnHotkey() {
    global gBusy
    if gBusy
        return
    gBusy := true
    try {
        text := CopySelection()
        result := SendToSpeaker(text)
        if (result = "empty")
            Tip("Nothing highlighted")
        else if (result = "loading")
            Tip("The voice is still loading, try again in a few seconds")
        else if (result = "toolong")
            Tip("Selection is too long to read")
        else if (result = "")
            SpeakerDown()
    } finally {
        gBusy := false
    }
}

; Copy the current selection without losing what the user had on the clipboard.
CopySelection() {
    ; Wait for Win to be released: Ctrl+C sent while Win is down becomes
    ; Win+Ctrl+C, which toggles Windows' colour filter.
    KeyWait("LWin", "T1")
    KeyWait("RWin", "T1")
    ; In a terminal, any copy key with nothing selected reaches the running
    ; program as an interrupt (it stopped Claude Code), so send no keys there:
    ; read the selection through UI Automation instead.
    if IsTerminal()
        return TerminalSelection()
    saved := ClipboardAll()
    text := ""
    try {
        A_Clipboard := ""
        Send("^c")
        if ClipWait(0.4)
            text := A_Clipboard
    } finally {
        A_Clipboard := saved
    }
    return text
}

IsTerminal() {
    return WinActive("ahk_exe WindowsTerminal.exe") || WinActive("ahk_class ConsoleWindowClass")
}

; Selected text of the focused terminal via UI Automation TextPattern, or "".
TerminalSelection() {
    static uia := ComObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", "{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}")
    try {
        ComCall(8, uia, "ptr*", &el := 0)                    ; GetFocusedElement
        el := ComValue(13, el)
        ComCall(16, el, "int", 10014, "ptr*", &pat := 0)     ; GetCurrentPattern(UIA_TextPatternId)
        if !pat {
            Tip("Could not read the terminal selection")
            return ""
        }
        textPattern := ComObjQuery(ComValue(13, pat), "{32eba289-3583-42c9-9c59-3b6d9a1e9b6a}") ; IUIAutomationTextPattern
        ComCall(5, textPattern, "ptr*", &ranges := 0)        ; GetSelection
        if !ranges
            return ""
        ranges := ComValue(13, ranges)
        ComCall(3, ranges, "int*", &count := 0)              ; get_Length
        text := ""
        loop count {
            ComCall(4, ranges, "int", A_Index - 1, "ptr*", &range := 0) ; GetElement
            range := ComValue(13, range)
            ComCall(12, range, "int", -1, "ptr*", &bstr := 0) ; GetText(-1)
            if bstr {
                text .= StrGet(bstr, "UTF-16")
                DllCall("oleaut32\SysFreeString", "ptr", bstr)
            }
        }
        return Trim(text, " `t`r`n")
    } catch as e {
        Tip("Could not read the terminal selection: " e.Message, 3000)
        return ""
    }
}

; POST the text to the speaker. Returns its answer, or "" if it is unreachable.
SendToSpeaker(text) {
    try {
        req := ComObject("WinHttp.WinHttpRequest.5.1")
        req.SetTimeouts(500, 500, 3000, 3000)
        req.Open("POST", SPEAKER_URL "/toggle", false)
        req.SetRequestHeader("Content-Type", "text/plain; charset=utf-8")
        req.SetRequestHeader("X-Read-Aloud", "1")
        if (text = "")
            req.Send()
        else
            req.Send(Utf8Bytes(text))
        if (req.Status = 413)
            return "toolong"
        return req.Status = 200 ? Trim(req.ResponseText) : ""
    } catch {
        return ""
    }
}

; True if a speaker answers /health, whether ready ("ok") or still loading.
SpeakerRunning() {
    try {
        req := ComObject("WinHttp.WinHttpRequest.5.1")
        req.SetTimeouts(300, 300, 1000, 1000)
        req.Open("GET", SPEAKER_URL "/health", false)
        req.Send()
        return req.Status = 200
    } catch {
        return false
    }
}

SpeakerDown() {
    global gLastLaunch
    if (A_TickCount - gLastLaunch < 20000 || SpeakerRunning()) {
        Tip("The speaker is still starting, try again in a few seconds")
        return
    }
    Tip("Starting the speaker, try again in a few seconds")
    StartSpeaker()
}

StartSpeaker() {
    global gLastLaunch
    gLastLaunch := A_TickCount
    try Run(SPEAKER_CMD, A_ScriptDir, "Hide")
    catch as e
        Tip("Could not start the speaker: " e.Message, 4000)
}

; WinHttp sends a plain string body in the system code page, which breaks
; non-ASCII text; send UTF-8 bytes as a byte SAFEARRAY instead.
Utf8Bytes(text) {
    size := StrPut(text, "UTF-8") - 1
    buf := Buffer(size)
    StrPut(text, buf, "UTF-8")
    arr := ComObjArray(0x11, size)                         ; VT_UI1
    psa := ComObjValue(arr)
    DllCall("oleaut32\SafeArrayAccessData", "ptr", psa, "ptr*", &data := 0)
    DllCall("RtlMoveMemory", "ptr", data, "ptr", buf, "uptr", size)
    DllCall("oleaut32\SafeArrayUnaccessData", "ptr", psa)
    return arr
}

Tip(msg, ms := 1500) {
    ToolTip(msg)
    SetTimer(() => ToolTip(), -ms)
}
