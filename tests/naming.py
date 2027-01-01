# SPDX-License-Identifier: LGPL-2.1-or-later
"""Do fillets keep their edges when the sketch below changes? freecadcmd tests/naming.py"""
import FreeCAD as App, Part, Sketcher
V=App.Vector
import sys
out=sys.stdout
print(App.Version()[:4],App.newDocument().UseHasher)
for closed in(True,False):
  for hist in (True,False):
    d=App.newDocument(); d.UseHasher=hist; b=d.addObject('PartDesign::Body','B'); s=b.newObject('Sketcher::SketchObject','S')
    P=[V(0,0),V(80,0),V(80,50),V(0,50)]
    for i in range(4): s.addGeometry(Part.LineSegment(P[i],P[(i+1)%4]))
    for i in range(4): s.addConstraint(Sketcher.Constraint('Coincident',i,2,(i+1)%4,1))
    for i,t in enumerate(('Horizontal','Vertical','Horizontal','Vertical')): s.addConstraint(Sketcher.Constraint(t,i))
    if closed: s.addConstraint(Sketcher.Constraint('Coincident',0,1,-1,1))
    x=s.addConstraint(Sketcher.Constraint('DistanceX',0,1,0,2,80)); s.addConstraint(Sketcher.Constraint('DistanceY',1,1,1,2,50))
    pad=b.newObject('PartDesign::Pad','P'); pad.Profile=s; pad.Length=10; d.recompute()
    f=b.newObject('PartDesign::Fillet','F'); n=[f'Edge{i}' for i,e in enumerate(pad.Shape.Edges,1) if e.BoundBox.ZLength>1]; f.Base=(pad,n); f.Radius=5; d.recompute()
    r=[f.isValid()]
    for v in(90,100,70): s.setDatum(x,v); d.recompute(); r.append(f.isValid())
    print('new',closed,hist,r,f.Base[1],file=out); App.closeDocument(d.Name)
