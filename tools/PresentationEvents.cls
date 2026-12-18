VERSION 1.0 CLASS
BEGIN
  MultiUse = -1  'True
END
Attribute VB_Name = "PresentationEvents"
Attribute VB_GlobalNameSpace = False
Attribute VB_Creatable = False
Attribute VB_PredeclaredId = False
Attribute VB_Exposed = False
Option Explicit

Public WithEvents App As PowerPoint.Application

Private launched As Boolean

Private Sub App_SlideShowBegin(ByVal Wn As SlideShowWindow)
    launched = False
End Sub

Private Sub App_SlideShowOnNext(ByVal Wn As SlideShowWindow)
    Dim trigger As Shape

    On Error Resume Next
    Set trigger = Wn.View.Slide.Shapes("PerformanceStudioTrigger")
    On Error GoTo 0

    If Not trigger Is Nothing And Not launched Then
        launched = LaunchPerformanceStudio(Wn)
    End If
End Sub
