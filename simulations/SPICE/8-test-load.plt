[Transient Analysis]
{
   Npanes: 2
   Active Pane: 1
   {
      traces: 2 {524290,0,"-I(R2)"} {524292,1,"V(bias,in_kepko)*I(KEPKO)"}
      X: ('m',0,0,0.002,0.02)
      Y[0]: ('m',0,-0.14,0.02,0.08)
      Y[1]: (' ',0,-2,2,20)
      Amps: ('m',0,0,0,-0.14,0.02,0.08)
      Units: "W" (' ',0,0,0,-2,2,20)
      Log: 0 0 0
      GridStyle: 1
   },
   {
      traces: 1 {34603011,0,"I(KEPKO)"}
      Parametric: "V(bias)"
      X: (' ',0,-100,20,100)
      Y[0]: ('m',0,-0.14,0.02,0.08)
      Y[1]: ('m',0,1e+308,0.02,-1e+308)
      Amps: ('m',0,0,0,-0.14,0.02,0.08)
      Log: 0 0 0
      GridStyle: 1
   }
}
