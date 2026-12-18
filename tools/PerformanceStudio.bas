Attribute VB_Name = "PerformanceStudio"
Option Explicit

#If VBA7 Then
    Private Declare PtrSafe Function GetForegroundWindow Lib "user32" () As LongPtr
#Else
    Private Declare Function GetForegroundWindow Lib "user32" () As Long
#End If

Public Events As PresentationEvents

Public Sub Auto_Open()
    Set Events = New PresentationEvents
    Set Events.App = Application
End Sub

Public Sub Auto_Close()
    Set Events = Nothing
End Sub

Public Function LaunchPerformanceStudio(ByVal Wn As PowerPoint.SlideShowWindow) As Boolean
#If VBA7 Then
    Dim showHwnd As LongPtr
#Else
    Dim showHwnd As Long
#End If
    Dim scriptPath As String
    Dim audienceUrl As String
    Dim command As String

    scriptPath = "C:\Show\presentation-kiosk-return.ps1"
    audienceUrl = "https://www.jackcapstaff.com/live/watch/2026-12-18/"

    On Error GoTo LaunchError
    If Dir$(scriptPath) = "" Then
        MsgBox "The kiosk helper was not found at:" & vbCrLf & scriptPath, _
               vbExclamation, "Performance Studio"
        Exit Function
    End If

    Wn.Activate
    showHwnd = GetForegroundWindow()
    If showHwnd = 0 Then
        MsgBox "Could not find the PowerPoint slideshow window.", _
               vbExclamation, "Performance Studio"
        Exit Function
    End If

    command = "powershell.exe -NoProfile -WindowStyle Hidden -File """ _
        & scriptPath & """ -Url """ & audienceUrl _
        & """ -SlideShowHwnd " & CStr(showHwnd)
    Shell command, vbHide
    LaunchPerformanceStudio = True
    Exit Function

LaunchError:
    MsgBox "Could not start Performance Studio:" & vbCrLf & Err.Description, _
           vbExclamation, "Performance Studio"
End Function
