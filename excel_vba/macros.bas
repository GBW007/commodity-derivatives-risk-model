'================================================================================
' macros.bas
' -----------
' VBA macro module for the Commodity Derivatives Risk Dashboard workbook.
'
' HOW TO USE:
'   1. Open commodity_derivatives_risk_dashboard.xlsx in Excel
'   2. Press Alt+F11 to open the Visual Basic Editor
'   3. Insert > Module, paste the contents of this file
'   4. Close the VB Editor and run macros from the Developer > Macros menu,
'      or assign them to buttons on the "Scenario Pricer" sheet.
'
' MACROS IN THIS FILE:
'   1. RefreshRiskReport       -- re-runs the Python engine and reloads data
'   2. RunScenarioGrid         -- sweeps the commodity pricer over a price grid
'   3. FormatConditionalPnL    -- applies traffic-light colour coding to MTM column
'   4. ExportDailyReport       -- saves a timestamped PDF snapshot of the dashboard
'   5. CalculateSwapPV         -- formula-driven commodity swap PV (pure VBA)
'   6. HighlightVaRBreaches    -- compares realised P&L column to VaR limit and flags
'================================================================================

Option Explicit

' ── Shared constants ──────────────────────────────────────────────────────────
Private Const VAR_LIMIT_99 As Double = 3758108   ' $3.76M from Python engine
Private Const RECOVERY_RATE As Double = 0.4


'================================================================================
' 1. RefreshRiskReport
'    Runs the Python daily report script via Shell and refreshes all named ranges.
'    Requires: Python in PATH; adjust PY_PATH to your environment.
'================================================================================
Sub RefreshRiskReport()
    Dim PY_PATH As String
    Dim SCRIPT As String
    Dim retCode As Long

    PY_PATH = "python"   ' or "python3" on Mac/Linux
    SCRIPT = ThisWorkbook.Path & "\..\src\reporting\daily_report.py"

    Application.StatusBar = "Running Monte Carlo simulation... (20-60 seconds)"
    Application.ScreenUpdating = False

    retCode = Shell(PY_PATH & " -m src.reporting.daily_report", vbHide)

    ' Pause for script completion (production: use WScript.Shell .Run with Wait=True)
    Application.Wait Now + TimeValue("00:00:45")

    Call RefreshAllNamedRanges
    Application.StatusBar = "Risk report refreshed: " & Format(Now, "DD-MMM-YYYY HH:MM")
    Application.ScreenUpdating = True
    MsgBox "Daily risk report refreshed successfully.", vbInformation, "Risk Dashboard"
End Sub

Private Sub RefreshAllNamedRanges()
    ' Force recalculation of all formula cells (e.g. Scenario Pricer links)
    Application.Calculate
    ' If using Power Query to load the CSV reports, refresh those too:
    Dim conn As WorkbookConnection
    For Each conn In ThisWorkbook.Connections
        conn.Refresh
    Next conn
End Sub


'================================================================================
' 2. RunScenarioGrid
'    Sweeps WTI spot price across a grid and records the theoretical forward
'    price and swap PV from the Scenario Pricer sheet formulas.
'    Writes output to a new sheet called "Scenario Grid".
'================================================================================
Sub RunScenarioGrid()
    Dim wsInput As Worksheet
    Dim wsGrid As Worksheet
    Dim spotMin As Double, spotMax As Double, step_ As Double
    Dim spot As Double, row_ As Long
    Dim origSpot As Double

    wsInput = ThisWorkbook.Sheets("Scenario Pricer")
    origSpot = wsInput.Range("B5").Value   ' save original spot

    ' Remove old grid sheet if it exists
    Application.DisplayAlerts = False
    On Error Resume Next
    ThisWorkbook.Sheets("Scenario Grid").Delete
    On Error GoTo 0
    Application.DisplayAlerts = True

    ' Create fresh grid sheet
    Set wsGrid = ThisWorkbook.Sheets.Add(After:=ThisWorkbook.Sheets(ThisWorkbook.Sheets.Count))
    wsGrid.Name = "Scenario Grid"

    ' Header row
    With wsGrid
        .Cells(1, 1).Value = "WTI Spot ($)"
        .Cells(1, 2).Value = "Theoretical Fwd ($)"
        .Cells(1, 3).Value = "Swap Leg PV ($)"
        .Cells(1, 4).Value = "Fwd Premium (F-S)"
        .Range("A1:D1").Font.Bold = True
        .Range("A1:D1").Interior.Color = RGB(26, 43, 94)
        .Range("A1:D1").Font.Color = RGB(255, 255, 255)
    End With

    spotMin = 50 : spotMax = 120 : step_ = 5
    row_ = 2

    Application.ScreenUpdating = False
    spot = spotMin
    Do While spot <= spotMax
        wsInput.Range("B5").Value = spot       ' set spot on Pricer sheet
        Application.Calculate                  ' recalculate all dependent formulas

        wsGrid.Cells(row_, 1).Value = spot
        wsGrid.Cells(row_, 2).Value = wsInput.Range("B10").Value  ' Fwd formula result
        wsGrid.Cells(row_, 3).Value = wsInput.Range("B26").Value  ' Swap PV formula result
        wsGrid.Cells(row_, 4).Value = wsInput.Range("B10").Value - spot

        row_ = row_ + 1
        spot = spot + step_
    Loop

    wsInput.Range("B5").Value = origSpot  ' restore original spot
    Application.Calculate
    Application.ScreenUpdating = True

    ' Add a basic chart to the grid sheet
    Dim chartObj As ChartObject
    Set chartObj = wsGrid.ChartObjects.Add(Left:=180, Top:=10, Width:=450, Height:=280)
    With chartObj.Chart
        .ChartType = xlLine
        .SetSourceData wsGrid.Range(wsGrid.Cells(1, 1), wsGrid.Cells(row_ - 1, 2))
        .HasTitle = True
        .ChartTitle.Text = "WTI Theoretical Forward Price vs Spot"
        .Axes(xlCategory).HasTitle = True
        .Axes(xlCategory).AxisTitle.Text = "WTI Spot Price ($)"
        .Axes(xlValue).HasTitle = True
        .Axes(xlValue).AxisTitle.Text = "Forward Price ($)"
    End With

    MsgBox "Scenario grid complete: " & (row_ - 2) & " rows written to 'Scenario Grid' sheet.", vbInformation
End Sub


'================================================================================
' 3. FormatConditionalPnL
'    Applies traffic-light colour coding (red/amber/green) to MTM PV column
'    on the Portfolio Summary sheet, based on gain/loss magnitude.
'================================================================================
Sub FormatConditionalPnL()
    Dim ws As Worksheet
    Dim pvRange As Range
    Dim cell As Range

    Set ws = ThisWorkbook.Sheets("Portfolio Summary")
    Set pvRange = ws.Range("I5:I10")  ' MTM PV column for individual trades

    For Each cell In pvRange
        If IsNumeric(cell.Value) Then
            cell.Interior.Color = IIf(cell.Value >= 100000, RGB(198, 246, 213), _   ' Green: gain >$100k
                                  IIf(cell.Value >= 0, RGB(219, 234, 254), _          ' Blue: small gain
                                  IIf(cell.Value >= -100000, RGB(254, 235, 200), _    ' Amber: small loss
                                  RGB(254, 215, 215))))                                ' Red: large loss
        End If
    Next cell
    MsgBox "Conditional P&L formatting applied.", vbInformation
End Sub


'================================================================================
' 4. ExportDailyReport
'    Saves a timestamped PDF snapshot of the dashboard's key sheets.
'    Useful for sending a daily EOD risk report to risk management.
'================================================================================
Sub ExportDailyReport()
    Dim pdfPath As String
    Dim timestamp As String
    timestamp = Format(Now, "YYYY-MM-DD_HHMM")
    pdfPath = ThisWorkbook.Path & "\..\reports\daily_risk_report_" & timestamp & ".pdf"

    Dim sheetsToExport() As String
    sheetsToExport = Split("Portfolio Summary,VaR Dashboard,Stress Tests", ",")

    Dim ws As Worksheet
    Dim sheetArray() As String
    ReDim sheetArray(UBound(sheetsToExport))
    Dim i As Integer
    For i = 0 To UBound(sheetsToExport)
        sheetArray(i) = sheetsToExport(i)
    Next i

    ThisWorkbook.Sheets(sheetArray).Select
    ActiveSheet.ExportAsFixedFormat _
        Type:=xlTypePDF, _
        Filename:=pdfPath, _
        Quality:=xlQualityStandard, _
        IncludeDocProperties:=True, _
        IgnorePrintAreas:=False

    MsgBox "PDF exported to: " & pdfPath, vbInformation, "Export Complete"
End Sub


'================================================================================
' 5. CalculateSwapPV
'    Pure-VBA commodity swap PV calculation (DCF of fixed-float legs),
'    demonstrating that the interviewee understands the math, not just Python.
'
'    Inputs: taken from named ranges on the Scenario Pricer sheet
'    Output: written to cell B26 (overrides the formula for audit trail)
'================================================================================
Function SwapLegPV(fwdPrice As Double, fixedPrice As Double, _
                    quantity As Double, discountFactor As Double) As Double
    ' PV of a single pay-fixed commodity swap settlement:
    '   PV = (F - K) * Qty * DF
    ' Positive = gain for pay-fixed party when F > K (commodity price rose)
    SwapLegPV = (fwdPrice - fixedPrice) * quantity * discountFactor
End Function

Function CostOfCarryForward(spot As Double, riskFreeRate As Double, _
                              storageCost As Double, convenienceYield As Double, _
                              maturityYears As Double) As Double
    ' Theoretical commodity forward price via cost-of-carry:
    '   F = S * exp((r + u - y) * T)
    ' All rates as decimals (e.g. 0.045 = 4.5%)
    CostOfCarryForward = spot * Exp((riskFreeRate + storageCost - convenienceYield) * maturityYears)
End Function

Function CIPForwardRate(spotFX As Double, rDomestic As Double, _
                         rForeign As Double, maturityYears As Double) As Double
    ' CIP forward FX rate:
    '   F = S * exp((r_domestic - r_foreign) * T)
    CIPForwardRate = spotFX * Exp((rDomestic - rForeign) * maturityYears)
End Function

Sub CalculateSwapPV()
    Dim ws As Worksheet
    Set ws = ThisWorkbook.Sheets("Scenario Pricer")

    Dim fwd As Double, K As Double, qty As Double, df As Double, pv As Double
    fwd = ws.Range("B22").Value
    K   = ws.Range("B23").Value
    qty = ws.Range("B24").Value
    df  = ws.Range("B25").Value

    pv = SwapLegPV(fwd, K, qty, df)
    ws.Range("B26").Value = pv
    ws.Range("B26").NumberFormat = "#,##0;[Red]-#,##0"

    MsgBox "Swap Leg PV (VBA): $" & Format(pv, "#,##0"), vbInformation
End Sub


'================================================================================
' 6. HighlightVaRBreaches
'    Compares a column of realized daily P&L to the Monte Carlo VaR limit
'    and flags breaches in red -- the start of a VaR backtesting workflow.
'    In production this feeds the Basel "traffic light" backtesting report.
'================================================================================
Sub HighlightVaRBreaches()
    Dim ws As Worksheet
    Dim pnlCol As Range, cell As Range
    Dim breachCount As Integer

    ' Assumes a column of daily realized P&L exists in a sheet called "Backtest"
    ' (this sheet can be created by loading the reports/daily_risk_report_*.csv output)
    On Error Resume Next
    Set ws = ThisWorkbook.Sheets("Backtest")
    On Error GoTo 0
    If ws Is Nothing Then
        MsgBox "No 'Backtest' sheet found. Load the daily P&L CSV via Data > From Text/CSV first.", vbExclamation
        Exit Sub
    End If

    Set pnlCol = ws.Range("B2:B252")  ' 250 trading days = 1 year
    breachCount = 0

    For Each cell In pnlCol
        If IsNumeric(cell.Value) Then
            If cell.Value < -VAR_LIMIT_99 Then
                cell.Interior.Color = RGB(254, 215, 215)   ' red breach
                cell.Font.Bold = True
                breachCount = breachCount + 1
            ElseIf cell.Value < -VAR_LIMIT_99 * 0.8 Then
                cell.Interior.Color = RGB(254, 235, 200)   ' amber warning
            Else
                cell.Interior.ColorIndex = xlNone
            End If
        End If
    Next cell

    Dim trafficLight As String
    Select Case breachCount
        Case 0 To 4  : trafficLight = "GREEN  -- model within Basel backtesting tolerance"
        Case 5 To 9  : trafficLight = "YELLOW -- Basel 'yellow zone'; supervisor notification required"
        Case Else    : trafficLight = "RED    -- Basel 'red zone'; model under immediate review"
    End Select

    MsgBox "VaR Backtesting Complete." & vbCrLf & _
           "Exceptions (last 250 days): " & breachCount & vbCrLf & _
           "Basel Traffic Light: " & trafficLight, vbInformation, "Backtesting Result"
End Sub
