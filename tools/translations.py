# SPDX-License-Identifier: LGPL-2.1-or-later
"""Collect the marked strings, write the .ts file and compile it.

    python3 tools/translations.py /path/to/lrelease
"""
import ast
import pathlib
import subprocess
import sys
from xml.sax.saxutils import escape

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = ROOT / "freecad" / "FeatureFlow"
TARGET = SOURCE / "resources" / "translations"

DE = {
    "Close the open sketch or dialog first.": "Bitte zuerst die offene Skizze oder den Dialog schließen.",
    "Repair these first: {}. Then choose this again.": "Bitte zuerst reparieren: {}. Danach noch einmal wählen.",
    "Fillets and other features now keep their edges when a dimension changes. Save the file to keep it that way.":
        "Verrundungen und andere Features behalten jetzt ihre Kanten, wenn sich ein Maß ändert. Speichere die Datei, damit es so bleibt.",
    "New files: fillets keep their edges when a dimension changes":
        "Neue Dateien: Verrundungen behalten ihre Kanten, wenn sich ein Maß ändert",
    "Keep References": "Bezüge festhalten",
    "For files made before: fillets and other features keep their edges and faces when a dimension changes. New files have this from the start":
        "Für ältere Dateien: Verrundungen und andere Features behalten ihre Kanten und Flächen, wenn sich ein Maß ändert. Neue Dateien können das von Anfang an",
    "Calculate": "Berechnen", "Force": "Kraft", "Pressure": "Druck", "Simulation": "Simulation",
    "Optimize Shape": "Form optimieren", "New Study": "Neue Studie", "Stress": "Spannung",
    "Deflection": "Verformung", "Safety Factor": "Sicherheitsfaktor",
    "Keep Material": "Material behalten", "Use as Body": "Als Körper übernehmen",
    "Save STL": "STL speichern",
    "Calculate how strong a part is, step by step":
        "Schritt für Schritt berechnen, wie viel ein Teil aushält",
    "The selected faces cannot move": "Die gewählten Flächen können sich nicht bewegen",
    "A force on the selected faces, spread evenly":
        "Eine Kraft auf die gewählten Flächen, gleichmäßig verteilt",
    "A pressure on the selected faces": "Ein Druck auf die gewählten Flächen",
    "These faces stay when the shape is optimized":
        "Diese Flächen bleiben beim Optimieren der Form erhalten",
    "Make the mesh and calculate stress, deflection and safety":
        "Netz erzeugen und Spannung, Verformung und Sicherheit berechnen",
    "Show the stress in color on the part": "Spannung farbig am Teil zeigen",
    "Show in color how far each place moves": "Farbig zeigen, wie weit sich jede Stelle bewegt",
    "Show in color how much reserve each place has":
        "Farbig zeigen, wie viel Reserve jede Stelle hat",
    "Take away the material that carries little. The result is checked afterwards":
        "Material wegnehmen, das wenig trägt. Das Ergebnis wird danach nachgerechnet",
    "A solid body for further features, assemblies and drawings":
        "Ein Volumenkörper für weitere Features, Baugruppen und Zeichnungen",
    "For 3D printing": "Für den 3D-Druck", "Own Material": "Eigenes Material", "Name": "Name",
    "Material": "Material", "Where is it held?": "Wo ist es fest?",
    "What acts on it?": "Was wirkt?", "Result": "Ergebnis", "Show": "Zeigen",
    "Move the deformation": "Verformung bewegen",
    "How strongly the deformation is exaggerated": "Wie stark die Verformung überhöht wird",
    "Save material": "Material sparen",
    "For the selected faces, or for the faces you click next":
        "Für die gewählten Flächen oder für die, die du als Nächstes anklickst",
    "Click the part to calculate first.": "Klicke zuerst das Teil an, das berechnet werden soll.",
    "1 face": "1 Fläche", "{} faces": "{} Flächen",
    "Show the faces in the model": "Flächen im Modell zeigen",
    "Something has changed since. Calculate again.":
        "Seitdem hat sich etwas geändert. Bitte neu berechnen.",
    "Young's modulus": "E-Modul", "Poisson's ratio": "Querkontraktionszahl",
    "Density": "Dichte", "Yield strength": "Streckgrenze",
    "Fast": "Schnell", "Normal": "Normal", "Fine": "Fein", "Optimized": "Optimiert",
    "Safety": "Sicherheit",
    "This document already has a study.": "Dieses Dokument hat schon eine Studie.",
    "Click one or more faces of the part (hold Ctrl or Cmd).":
        "Klicke eine oder mehrere Flächen des Teils an (Strg oder Cmd halten).",
    "Held and loaded faces stay.": "Feste und belastete Flächen bleiben.",
    "Held and loaded faces stay, and {} more.":
        "Feste und belastete Flächen bleiben, dazu {} weitere.",
    "The part yields: the stress exceeds the yield strength.":
        "Das Teil gibt nach: Die Spannung liegt über der Streckgrenze.",
    "It holds, but with little reserve.": "Es hält, aber mit wenig Reserve.",
    "It holds. The part could carry {} times this load before it yields.":
        "Es hält. Das Teil trägt das {}-Fache dieser Last, bevor es nachgibt.",
    "The highest stress is at the edge of a fixed face, where the calculation tends to show "
    "too much.":
        "Die höchste Spannung liegt am Rand einer festen Fläche. Dort zeigt die Rechnung eher "
        "zu viel an.",
    "{} instead of {}, so {} % lighter.": "{} statt {}, also {} % leichter.",
    "Safety factor {}, deflection {}.": "Sicherheitsfaktor {}, Verformung {}.",
    "Keep {} %": "{} % behalten", "Cancelled.": "Abgebrochen.",
    "“{}” is in the model tree.": "„{}“ steht im Modellbaum.",
    "How strong is “{}”, and where can material go?":
        "Wie viel hält „{}“ aus, und wo kann Material weg?",
    "Straight onto the face; for holes downwards":
        "Senkrecht auf die Fläche, bei Bohrungen nach unten",
    "Reverse": "Umkehren", "Saved: {}": "Gespeichert: {}",
    "Yield strength {}, modulus {}": "Streckgrenze {}, E-Modul {}", "Along {}": "In Richtung {}",
    "Set here:": "Hier gesetzt:",
    "No mesh could be made. Does the part have tiny edges or faces, or gaps?":
        "Es ließ sich kein Netz erzeugen. Hat das Teil winzige Kanten oder Flächen oder Lücken?",
    "The solver found no solution. Try a finer or coarser setting.":
        "Der Löser hat keine Lösung gefunden. Versuche eine feinere oder gröbere Einstellung.",
    "A load has no effect on the part.": "Eine Last wirkt nicht auf das Teil.",
    "Fix at least one face.": "Fixiere mindestens eine Fläche.",
    "Making the mesh": "Netz wird erzeugt", "Calculating": "Wird berechnet",
    "Finding the best shape": "Beste Form wird gesucht",
    "Smoothing the shape": "Form wird geglättet",
    "Checking the new shape": "Neue Form wird nachgerechnet",
    "Steel S235": "Stahl S235", "Steel S355": "Stahl S355",
    "Steel C45, normalized": "Stahl C45, normalgeglüht",
    "Steel 42CrMo4, tempered": "Stahl 42CrMo4, vergütet",
    "Stainless steel 1.4301": "Edelstahl 1.4301",
    "Cast iron GJS-400-15": "Gusseisen GJS-400-15",
    "Aluminum 6060 T66": "Aluminium 6060 T66", "Aluminum 6082 T6": "Aluminium 6082 T6",
    "Aluminum 7075 T6": "Aluminium 7075 T6", "Titanium Ti-6Al-4V": "Titan Ti-6Al-4V",
    "Plastic POM": "Kunststoff POM", "Plastic ABS": "Kunststoff ABS",
    "Plastic PETG": "Kunststoff PETG", "Plastic PLA": "Kunststoff PLA",
    "Optimized Shape": "Optimierte Form", "{} (optimized)": "{} (optimiert)",
    "Result of the Optimized Shape": "Ergebnis der optimierten Form",
    "The part has no solid body.": "Das Teil hat keinen einzelnen Volumenkörper.",
    "Add a force or a pressure.": "Setze eine Kraft oder einen Druck an.",
    "Choose a material.": "Wähle ein Material.",
    "“{}” has lost its face. Set it again.":
        "„{}“ hat seine Fläche verloren. Bitte neu setzen.",
    "{} was not found. FreeCAD usually brings it along.":
        "{} wurde nicht gefunden. Normalerweise bringt FreeCAD es mit.",
    "The new shape is there, but it could not be checked.":
        "Die neue Form ist da, ließ sich aber nicht nachrechnen.",
    "The calculation stopped: {}": "Die Berechnung ist abgebrochen: {}",
    "Shape not deformed": "Unverformt gezeigt", "Deformation × {}": "Verformung × {}",
    "Center Lines": "Mittellinien", "All Holes": "Alle Bohrungen",
    "Selected Circles": "Ausgewählte Kreise", "Between Two Lines": "Zwischen zwei Linien",
    "Between Two Points": "Zwischen zwei Punkten", "Of a Face": "Einer Fläche",
    "Center marks and center lines for all holes and round parts, in the selected "
    "views or in all. Click again to remove them":
        "Mittelkreuze und Mittellinien für alle Bohrungen und runden Teile, in den "
        "ausgewählten Ansichten oder in allen. Noch einmal klicken entfernt sie",
    "There are no holes or round parts in these views.":
        "In diesen Ansichten gibt es keine Bohrungen oder runden Teile.",
    "Apply DIN EN ISO": "DIN EN ISO anwenden",
    "Line widths, line types, arrows and lettering of this drawing after DIN EN ISO. "
    "New drawings have them from the start":
        "Linienbreiten, Linienarten, Pfeile und Schrift dieser Zeichnung nach DIN EN ISO. "
        "Neue Zeichnungen haben sie von Anfang an",
    "Done": "Fertig", "Ordinate Dimensions": "Ordinatenmaße", "Dimensions from an Edge": "Maße ab Bezugskante",
    "Dimensions from Here": "Maße ab hier", "Arrange Dimensions": "Maße anordnen",
    "Interrupt Lines": "Linien unterbrechen", "Jog": "Haken", "Dimension line": "Maßhilfslinie",
    "Interrupt lines at crossings": "Linien an Kreuzungen unterbrechen",
    "Click an edge or a zero point, then everything to measure from there. Each number "
    "stands at its own line; drag it aside to bend the line":
        "Bezugskante oder Nullpunkt anklicken, dann alles, was von dort bemaßt werden soll. "
        "Jede Zahl steht an ihrer eigenen Linie. Seitlich ziehen gibt der Linie einen Haken",
    "Click an edge or a zero point, then everything to measure from there with "
    "parallel dimensions":
        "Bezugskante oder Nullpunkt anklicken, dann alles, was von dort mit parallelen Maßen "
        "bemaßt werden soll",
    "Even spacing: the first dimension 10 mm from the outline, each further one 7 mm. "
    "For the selected views or dimensions, or for the whole sheet":
        "Gleichmäßige Abstände: das erste Maß 10 mm von der Kontur, jedes weitere 7 mm. "
        "Für die gewählten Ansichten oder Maße, sonst für das ganze Blatt",
    "Interrupt extension and dimension lines where they cross other dimensions. For "
    "the selected dimensions or for all. Click again to close the lines":
        "Hilfs- und Maßlinien unterbrechen, wo sie andere Maße kreuzen. Für die gewählten"
        " Maße oder für alle. Nochmal klicken schließt die Linien",
    "Save the sheet as DXF, with ordinates and interrupted lines as they are shown":
        "Das Blatt als DXF speichern, mit Koordinatenmaßen und unterbrochenen Linien wie "
        "angezeigt",
    "Temperature": "Temperatur",
    "Heating Power": "Heizleistung",
    "Air or Liquid": "Luft oder Flüssigkeit",
    "Heat": "Wärme",
    "The selected faces have this temperature": "Die gewählten Flächen haben diese Temperatur",
    "Heat that flows into the selected faces, in watts":
        "Wärme, die in die gewählten Flächen fließt, in Watt",
    "The selected faces give off heat to air or a liquid":
        "Die gewählten Flächen geben Wärme an Luft oder eine Flüssigkeit ab",
    "A load that stays: stress, deflection and safety":
        "Eine Last, die bleibt: Spannung, Verformung und Sicherheit",
    "How the part vibrates by itself, and at which frequencies":
        "Wie das Teil von selbst schwingt und bei welchen Frequenzen",
    "Loads that change with time: shocks, vibration, sudden loads":
        "Lasten, die sich mit der Zeit ändern: Stöße, Vibration, plötzliche Lasten",
    "Temperatures, and the stresses that come from them":
        "Temperaturen und die Spannungen, die daraus entstehen",
    "Click or drag to see a moment": "Klicken oder ziehen zeigt einen Zeitpunkt",
    "How does the load change?": "Wie verläuft die Last?",
    "Automatic": "Automatisch",
    "Large deformations": "Große Verformungen",
    "For thin and soft parts that bend a lot: the load is followed step by step. "
    "Takes much longer":
        "Für dünne und weiche Teile, die sich stark biegen: Die Last wird schrittweise "
        "verfolgt. Dauert deutlich länger",
    "Over time": "Zeitverlauf",
    "How the part warms up from 20 °C, instead of the final state":
        "Wie sich das Teil von 20 °C aus erwärmt, statt des Endzustands",
    "Highest": "Höchstwert",
    "The highest value of each place over the whole time":
        "Der höchste Wert jeder Stelle über die ganze Zeit",
    "Heat conductivity": "Wärmeleitfähigkeit",
    "Thermal expansion": "Wärmeausdehnung",
    "Specific heat": "Wärmekapazität",
    "Temperature of the air or liquid": "Temperatur der Luft oder Flüssigkeit",
    "Heat transfer: still air about 10, fan 50, flowing water 1000":
        "Wärmeübergang: ruhende Luft etwa 10, Lüfter 50, strömendes Wasser 1000",
    "Frequency": "Frequenz",
    "Damping": "Dämpfung",
    "Look at": "Zeitraum",
    "All parts": "Alle Teile",
    "Fix a face to see the stresses as well.":
        "Fixiere eine Fläche, um auch die Spannungen zu sehen.",
    "It holds.": "Es hält.",
    "{} % of the load": "{} % der Last",
    "Shape {}": "Form {}",
    "Conductivity {}, expansion {}": "Leitfähigkeit {}, Ausdehnung {}",
    "Nothing should shake it near these frequencies. The lowest one is {} turns per "
    "minute.":
        "Nahe diesen Frequenzen sollte nichts daran rütteln. Die niedrigste entspricht {}"
        " Umdrehungen pro Minute.",
    "From {} to {}.": "Von {} bis {}.",
    "Static": "Statisch",
    "Dynamic": "Dynamisch",
    "Suddenly, then constant": "Plötzlich, dann konstant",
    "Rising evenly": "Gleichmäßig steigend",
    "Shock": "Stoß",
    "Vibration": "Vibration",
    "“{}” is not connected to anything that is held. Do the parts touch?":
        "„{}“ hängt an nichts, das fixiert ist. Berühren sich die Teile?",
    "“{}” has no way to give off heat. Add a temperature, or air or liquid.":
        "„{}“ kann die Wärme nicht abgeben. Gib eine Temperatur oder Luft oder "
        "Flüssigkeit an.",
    "At {} % of the way no balance was found: the part gives way there, or the "
    "deformation is too large for this mesh.":
        "Bei {} % des Wegs wurde kein Gleichgewicht gefunden: Das Teil gibt dort nach, "
        "oder die Verformung ist zu groß für dieses Netz.",
    "The parts could not be joined.": "Die Teile ließen sich nicht verbinden.",
    "Joined Parts": "Verbundene Teile",
    "The assembly has no parts to be seen.": "Die Baugruppe hat keine sichtbaren Teile.",
    "Add a temperature or a heating power.": "Gib eine Temperatur oder eine Heizleistung an.",
    "The heat has to go somewhere: add a temperature, or air or liquid.":
        "Die Wärme muss irgendwohin: Gib eine Temperatur oder Luft oder Flüssigkeit an.",
    "Movement": "Bewegung", "Other material: {}": "Anderes Material: {}",
    "There are no dimensions with extension lines here.":
        "Hier gibt es keine Maße mit Hilfslinien.",
    "Click the edge or the zero point to measure from.":
        "Bezugskante oder Nullpunkt anklicken.",
    "Now click the edges, corners and holes to measure. Esc ends.":
        "Jetzt Kanten, Ecken und Bohrungen anklicken. Esc beendet.",
    "Click an edge, a corner or a hole of the same view.":
        "Eine Kante, Ecke oder Bohrung derselben Ansicht anklicken.",
    "This needs a level or upright edge, a corner or a hole.":
        "Das braucht eine waagerechte oder senkrechte Kante, eine Ecke oder eine Bohrung.",
    "This edge does not fit. Click its end points instead.":
        "Diese Kante passt nicht. Klick stattdessen ihre Endpunkte an.",
    "This is at the zero point itself.": "Das liegt am Nullpunkt selbst.",
    "This dimension is already there.": "Dieses Maß gibt es schon.",
    "Drawing from Model": "Zeichnung aus Modell", "Empty Sheet": "Leeres Blatt",
    "Empty Sheet from Template": "Leeres Blatt aus Vorlage",
    "Model Dimensions": "Modellmaße", "Parts List": "Stückliste",
    "Sheet with front, top, side and isometric view of the selected part or assembly":
        "Blatt mit Vorder-, Drauf-, Seiten- und 3D-Ansicht des ausgewählten Teils oder der Baugruppe",
    "Bring the dimensions of the model's sketches and features onto the sheet":
        "Maße aus den Skizzen und Features des Modells auf das Blatt übernehmen",
    "Parts list with a numbered balloon for each part of the assembly. "
    "Click again after a change to add new parts":
        "Stückliste mit einer Positionsnummer für jedes Teil der Baugruppe. "
        "Nach einer Änderung noch einmal klicken, um neue Teile aufzunehmen",
    "Existing dimensions": "Vorhandene Maße", "Length": "Länge",
    "Diameter": "Durchmesser", "Radius": "Radius",
    "This dimension does not fit the selection.": "Dieses Maß passt nicht zur Auswahl.",
    "FreeCAD offers no point to measure from here.":
        "FreeCAD bietet hier keinen Punkt zum Messen an.",
    "Open a drawing first.": "Öffne zuerst eine Zeichnung.",
    "FreeCAD is still computing the views. Try again in a moment.":
        "FreeCAD berechnet die Ansichten noch. Versuche es gleich noch einmal.",
    "This needs a drawing of a part with sketches.":
        "Dafür braucht es die Zeichnung eines Teils mit Skizzen.",
    "Dimensions added: {}.": "Maße hinzugefügt: {}.",
    "Already there: {}.": "Schon vorhanden: {}.",
    "Not visible in any view: {}.": "In keiner Ansicht sichtbar: {}.",
    "Item": "Pos.", "Part": "Teil", "Quantity": "Menge",
    "Select the part or assembly to draw first.":
        "Wähle zuerst das Teil oder die Baugruppe für die Zeichnung aus.",
    "Open a drawing of an assembly first.": "Öffne zuerst die Zeichnung einer Baugruppe.",
    "Not visible in this view, so without a balloon:":
        "In dieser Ansicht nicht sichtbar, deshalb ohne Positionsnummer:",
    "Modern icons (with a FeatureFlow theme in all of FreeCAD, after a restart)":
        "Moderne Symbole (mit einem FeatureFlow-Theme in ganz FreeCAD, nach einem Neustart)",
    "Choose theme (FeatureFlow Dark or Light)": "Theme wählen (FeatureFlow Dark oder Light)",
    "The sketch is already defined here, so this is a driven dimension.":
        "Die Skizze ist hier schon bestimmt, deshalb wird es ein gesteuertes Maß.",
    "Dimension circles from their centers, enter values beside the pointer":
        "Kreise vom Mittelpunkt aus bemaßen, Werte neben dem Mauszeiger eingeben",
    "Width": "Breite", "Path": "Pfad", "Change value": "Wert ändern",
    "Not changed: it conflicts with the other mates.":
        "Nicht geändert: Widerspruch zu anderen Verknüpfungen.",
    "Exit Sketch": "Skizze schließen", "Accept": "OK", "Cancel": "Abbrechen",
    "Discard sketch changes": "Skizzenänderungen verwerfen",
    "Leave the sketch and discard all changes made since it was opened?":
        "Skizze verlassen und alle Änderungen seit dem Öffnen verwerfen?",
    "Show accept and cancel at the top right of the 3D view":
        "Bestätigen und Abbrechen oben rechts in der 3D-Ansicht anzeigen",
    "Collinear": "Kollinear", "Coradial": "Coradial", "Midpoint": "Mittelpunkt",
    "Existing relations": "Vorhandene Beziehungen", "Delete relation": "Beziehung löschen",
    "Not added: the sketch would be over-defined.":
        "Nicht hinzugefügt: Die Skizze wäre überdefiniert.",
    "This relation does not fit the selection.": "Diese Beziehung passt nicht zur Auswahl.",
    "Show the relations that fit the selected sketch entities, and the existing ones":
        "Zur Auswahl passende und vorhandene Beziehungen anzeigen",
    "Show fitting relations, mates and dimensions beside the pointer":
        "Passende Beziehungen, Verknüpfungen und Maße neben der Maus anzeigen",
    "Sketch": "Skizze", "Reference Geometry": "Referenzgeometrie", "Plane": "Ebene",
    "Axis": "Achse", "Coordinate System": "Koordinatensystem", "Point": "Punkt",
    "Smart Dimension": "Intelligente Bemaßung", "Line": "Linie", "Single Line": "Einzelne Linie",
    "Rectangle": "Rechteck", "Corner Rectangle": "Rechteck über Ecken",
    "Center Rectangle": "Rechteck mit Mittelpunkt", "Circle": "Kreis",
    "Perimeter Circle": "Umkreis", "Arc": "Kreisbogen",
    "Centerpoint Arc": "Kreisbogen mit Mittelpunkt", "3 Point Arc": "3-Punkt-Kreisbogen",
    "Trim Entities": "Elemente trimmen", "Extend Entities": "Elemente verlängern",
    "Split Entities": "Elemente aufteilen", "Extruded Boss": "Linear ausgetragen",
    "Extruded Cut": "Linearer Schnitt", "Fillet": "Verrundung", "Chamfer": "Fase",
    "Measure": "Messen", "Mate": "Verknüpfung", "Lock": "Sperren", "Hinge": "Scharnier",
    "Concentric": "Konzentrisch", "Slider": "Schieber", "Ball": "Kugelgelenk",
    "Distance": "Abstand", "Parallel": "Parallel", "Perpendicular": "Senkrecht",
    "Angle": "Winkel", "Rack and Pinion": "Zahnstange und Ritzel", "Screw": "Schraube",
    "Gear / Belt": "Zahnrad / Riemen", "Features": "Features",
    "Revolved Boss": "Rotiert ausgetragen", "Swept Boss": "Ausgetragen",
    "Lofted Boss": "Ausgeformt", "Hole Wizard": "Bohrungsassistent",
    "Revolved Cut": "Rotierter Schnitt", "Swept Cut": "Ausgetragener Schnitt",
    "Lofted Cut": "Ausgeformter Schnitt", "Linear Pattern": "Lineares Muster",
    "Circular Pattern": "Kreismuster", "Combined Pattern": "Kombiniertes Muster",
    "Draft": "Formschräge", "Shell": "Wandung", "Mirror": "Spiegeln",
    "Combine": "Kombinieren", "Slot": "Langloch", "Spline": "Spline", "Polygon": "Polygon",
    "Sketch Fillet": "Skizze verrunden", "Sketch Chamfer": "Skizze fasen",
    "Convert Entities": "Elemente übernehmen", "Offset Entities": "Elemente offset",
    "Mirror Entities": "Elemente spiegeln", "Construction Geometry": "Hilfsgeometrie",
    "New": "Neu", "Open": "Öffnen", "Save": "Speichern", "Undo": "Rückgängig", "Redo": "Wiederholen",
    "Examples": "Beispiele", "Recent files": "Zuletzt verwendet",
    "Change the workbench": "Arbeitsbereich wechseln",
    "FreeCAD's other workbenches, such as FEM or Part. Back from there the same way":
        "FreeCADs andere Arbeitsbereiche, etwa FEM oder Part. Zurück geht es dort genauso",
    "Add Relation": "Beziehung hinzufügen", "Coincident": "Deckungsgleich",
    "Horizontal": "Horizontal", "Vertical": "Vertikal", "Tangent": "Tangential",
    "Equal": "Gleich", "Symmetric": "Symmetrisch", "Fix": "Fixieren",
    "Surfaces": "Oberflächen", "Extruded Surface": "Linear ausgetragene Oberfläche",
    "Revolved Surface": "Rotierte Oberfläche", "Swept Surface": "Ausgetragene Oberfläche",
    "Lofted Surface": "Ausgeformte Oberfläche", "Boundary Surface": "Begrenzungsfläche",
    "Filled Surface": "Gefüllte Oberfläche", "Extend Surface": "Oberfläche verlängern",
    "Offset Surface": "Offset-Oberfläche", "Knit Surface": "Oberfläche zusammenfügen",
    "Evaluate": "Evaluieren", "Section View": "Schnittansicht", "Check": "Prüfen",
    "Deviation Analysis": "Abweichungsanalyse", "Dependencies": "Abhängigkeiten",
    "Design Table": "Tabelle", "Assembly": "Baugruppe", "New Assembly": "Neue Baugruppe",
    "Insert Components": "Komponenten einfügen", "New Part": "Neues Teil",
    "Mechanical Mate": "Mechanische Verknüpfung", "Existing mates": "Vorhandene Verknüpfungen",
    "Flip alignment": "Ausrichtung umkehren", "Delete": "Löschen",
    "Delete mate": "Verknüpfung löschen",
    "Fixed as the first part:": "Als erstes Teil fixiert:",
    "Other mates prevent flipping.": "Andere Verknüpfungen verhindern das Umkehren.",
    "This mate does not fit the selection.": "Diese Verknüpfung passt nicht zur Auswahl.",
    "Not added: it conflicts with the existing mates.":
        "Nicht hinzugefügt: Widerspruch zu vorhandenen Verknüpfungen.",
    "Double-click the assembly to work on first.":
        "Bitte zuerst die gewünschte Baugruppe doppelklicken.",
    "Select faces, edges or points of two parts (hold Ctrl or Cmd).":
        "Flächen, Kanten oder Punkte zweier Teile wählen (Strg oder Cmd halten).",
    "Show the mates that fit the two selected parts, and the existing ones":
        "Zu den zwei gewählten Teilen passende und vorhandene Verknüpfungen anzeigen",
    "Fix / Float": "Fixieren / Lösen", "Exploded View": "Explosionsansicht",
    "Motion Study": "Bewegungsstudie", "Bill of Materials": "Stückliste",
    "Solve Mates": "Verknüpfungen lösen", "Drawing": "Zeichnung",
    "Model View": "Modellansicht", "Projected Views": "Projizierte Ansichten",
    "Detail View": "Detailansicht", "Break View": "Bruchkantenansicht", "Note": "Bezugshinweis",
    "Balloon": "Stücklistensymbol", "Surface Finish": "Oberflächenangabe",
    "Weld Symbol": "Schweißsymbol", "Hatch": "Schraffur",
    "Export DXF": "DXF exportieren", "Front": "Vorderseite", "Back": "Rückseite", "Left": "Links",
    "Right": "Rechts", "Top": "Oben", "Bottom": "Unten", "Isometric": "Isometrisch",
    "Normal To": "Normal auf", "Zoom to Fit": "Einpassen",
    "Display Style": "Anzeigeart", "Rebuild": "Modellneuaufbau",
    "View Orientation (Space)": "Ansichtsausrichtung (Leertaste)",
    "FeatureFlow Options": "FeatureFlow-Optionen",
    "Mouse, keys and command bar settings": "Einstellungen für Maus, Tasten und Befehlsleiste",
    "Several bodies exist. Double-click the one to work on.":
        "Es gibt mehrere Körper. Bitte den gewünschten doppelklicken.",
    "Start a sketch on the selected plane or face, edit the selected sketch, or leave the open sketch":
        "Skizze auf der gewählten Ebene oder Fläche beginnen, die gewählte Skizze bearbeiten "
        "oder die offene Skizze verlassen",
    "Add material by extruding a sketch. Starts a sketch if there is none":
        "Material durch Extrudieren einer Skizze hinzufügen. Beginnt eine Skizze, wenn keine da ist",
    "Add material by revolving a sketch. Starts a sketch if there is none":
        "Material durch Rotieren einer Skizze hinzufügen. Beginnt eine Skizze, wenn keine da ist",
    "Remove material by extruding a sketch. Starts a sketch if there is none":
        "Material durch Extrudieren einer Skizze entfernen. Beginnt eine Skizze, wenn keine da ist",
    "Remove material by revolving a sketch. Starts a sketch if there is none":
        "Material durch Rotieren einer Skizze entfernen. Beginnt eine Skizze, wenn keine da ist",
    "Look straight at the open sketch or the selected face":
        "Senkrecht auf die offene Skizze oder die gewählte Fläche blicken",
    "Familiar CAD keys (S, F, Space, Ctrl+1 to Ctrl+8, Ctrl+B)":
        "Gewohnte CAD-Tasten (S, F, Leertaste, Strg/Cmd+1 bis 8, Strg/Cmd+B)",
    "Rotate, move and zoom with the middle mouse button":
        "Mit der mittleren Maustaste drehen, verschieben und zoomen",
    "Switch tabs automatically": "Register automatisch wechseln",
    "Structure": "Struktur",
    "Hide FreeCAD's toolbars that the command bar replaces":
        "FreeCAD-Leisten ausblenden, die die Befehlsleiste ersetzt",
    "Show the task panel on the left at full height":
        "Aufgaben links in voller Höhe anzeigen",
    "Open the Claude app": "Claude-App öffnen",
    "Install the extension again": "Erweiterung erneut installieren",
    "Allow Python code": "Python-Code erlauben",
    "Claude connected": "Claude verbunden",
    "Claude can see and change your open models. Click to disconnect.":
        "Claude kann deine offenen Modelle sehen und ändern. Zum Trennen klicken.",
    "Build with the Claude app in this FreeCAD window":
        "Mit der Claude-App in diesem FreeCAD-Fenster bauen",
    "The connection could not be opened.": "Die Verbindung konnte nicht geöffnet werden.",
    "Connect Claude": "Claude verbinden",
    "Connect and install": "Verbinden und installieren",
    "Let the Claude app see and change your open FreeCAD models?":
        "Darf die Claude-App deine offenen FreeCAD-Modelle sehen und ändern?",
    "What Claude looks at, such as object names, sizes and pictures of the model, goes to "
    "Anthropic as part of your chat. Each change can be undone in FreeCAD. The "
    "connection ends when you switch it off, leave FeatureFlow or close FreeCAD.\n\nThe Claude app opens "
    "next and asks to install the FeatureFlow extension. This is needed once.":
        "Was Claude sich ansieht, etwa Objektnamen, Maße und Bilder des Modells, geht als Teil "
        "deines Chats an Anthropic. Jede Änderung lässt sich in FreeCAD rückgängig machen. Die "
        "Verbindung endet, wenn du sie ausschaltest, FeatureFlow verlässt oder FreeCAD "
        "schließt.\n\nGleich öffnet sich die Claude-App und fragt, ob sie die "
        "FeatureFlow-Erweiterung installieren soll. Das ist nur einmal nötig.",
    "With Python, Claude can use all of FreeCAD, but also reach your files and the "
    "internet like any program you start. Read the code in the Claude app before you "
    "approve it. Allow it until FreeCAD closes?":
        "Mit Python kann Claude ganz FreeCAD nutzen, aber auch auf deine Dateien und das "
        "Internet zugreifen wie jedes Programm, das du startest. Lies den Code in der "
        "Claude-App, bevor du ihn bestätigst. Bis zum Schließen von FreeCAD erlauben?",
    "No app opened the extension. Install the Claude app from claude.com/download, "
    "then open this file with it:":
        "Keine App hat die Erweiterung geöffnet. Installiere die Claude-App von "
        "claude.com/download und öffne dann diese Datei damit:",
    "The Claude app was not found. You can get it from claude.com/download.":
        "Die Claude-App wurde nicht gefunden. Du bekommst sie auf claude.com/download.",
    "Show text below icons": "Text unter Symbolen anzeigen",
    "These settings apply only while FeatureFlow is active.":
        "Diese Einstellungen gelten nur, solange FeatureFlow aktiv ist.",
    "No gravity": "Keine Schwerkraft",
    "Motor": "Motor",
    "rpm": "U/min",
    "Spring": "Feder",
    "Damper": "Dämpfer",
    "Only an assembly can move.": "Nur eine Baugruppe kann sich bewegen.",
    "Fix one part of the assembly: Assembly tab, Fix / Float.":
        "Fixiere ein Teil der Baugruppe: Tab Baugruppe, Fixieren / Lösen.",
    "The parts have no mates yet.": "Die Teile haben noch keine Verknüpfungen.",
    "Add a motor, a force or gravity.":
        "Füge einen Motor, eine Kraft oder die Schwerkraft hinzu.",
    "A motor, spring or damper has lost its mate. Choose another one.":
        "Ein Motor, eine Feder oder ein Dämpfer hat seine Verknüpfung verloren. Wähle "
        "eine andere.",
    "“{}” cannot be calculated as a movement.":
        "„{}“ lässt sich nicht als Bewegung berechnen.",
    "“{}” is hidden, but a mate needs it.":
        "„{}“ ist ausgeblendet, wird aber für eine Verknüpfung gebraucht.",
    "How an assembly moves with motors, springs, forces and weight":
        "Wie sich eine Baugruppe mit Motoren, Federn, Kräften und Gewicht bewegt",
    "The mate whose values are shown": "Die Verknüpfung, deren Werte gezeigt werden",
    "Turns or pushes a mate, with a speed or a force":
        "Dreht oder schiebt eine Verknüpfung, mit Geschwindigkeit oder Kraft",
    "Pulls a mate back to where it stands now":
        "Zieht eine Verknüpfung dorthin zurück, wo sie jetzt steht",
    "Slows a mate down, like friction": "Bremst eine Verknüpfung, ähnlich wie Reibung",
    "Duration": "Dauer",
    "Mate Force": "Gelenkkraft",
    "Position": "Weg",
    "Speed": "Tempo",
    "No mate can turn or slide. A concentric mate can, for example.":
        "Keine Verknüpfung kann sich drehen oder schieben. Eine konzentrische kann es zum"
        " Beispiel.",
    "A given speed, or a given torque or force":
        "Feste Geschwindigkeit, oder festes Drehmoment oder feste Kraft",
    "Play the movement": "Bewegung abspielen",
    "Density {}": "Dichte {}",
    "The motor needs up to {}, on average {}.": "Der Motor braucht bis zu {}, im Mittel {}.",
    "Without mates: {}.": "Ohne Verknüpfung: {}.",
    "Gravity {}": "Schwerkraft {}",
    "Motion": "Bewegung",
    "Nothing can move: the mates hold every part.":
        "Nichts kann sich bewegen: Die Verknüpfungen halten alle Teile fest.",
    "The movement is blocked after {} s: the mates do not let the parts go on. Is "
    "there a second motor, or a dead center?":
        "Die Bewegung ist nach {} s blockiert: Die Verknüpfungen lassen die Teile nicht "
        "weiter. Gibt es einen zweiten Motor oder einen Totpunkt?",
    "Collisions": "Zusammenstöße",
    "Parts push each other away instead of passing through. "
    "Parts with a mate between them do not collide":
        "Teile stoßen aneinander, statt durcheinander durchzugleiten. "
        "Teile mit einer gemeinsamen Verknüpfung stoßen nicht zusammen",
    "Friction": "Reibung",
    "Bounce": "Rückprall",
    "Coefficient of friction: about 0.15 for steel on steel":
        "Reibungszahl: etwa 0,15 für Stahl auf Stahl",
    "How much of its speed a part keeps when it bounces: 0 to 1":
        "Wie viel Tempo ein Teil beim Abprallen behält: 0 bis 1",
    "Contact": "Kontakt",
    "“{}” and “{}” overlap from the start, so they do not collide.":
        "„{}“ und „{}“ stecken von Anfang an ineinander und stoßen deshalb nicht zusammen.",
    "After {} s “{}” is pressed against “{}” and cannot get out of the way. Use a "
    "motor with a torque or force instead of a speed, or a shorter duration.":
        "Nach {} s wird „{}“ gegen „{}“ gedrückt und kann nicht ausweichen. Nimm einen "
        "Motor mit Drehmoment oder Kraft statt fester Geschwindigkeit, oder eine kürzere Dauer.",
    "VTK was not found, which FreeCAD usually brings along. Switch off “Collisions”.":
        "VTK wurde nicht gefunden, das FreeCAD sonst mitbringt. Schalte „Zusammenstöße“ aus.",
    "Permanent bending": "Bleibende Verformung",
    "Beyond the yield strength the material stays bent. The load is put on and taken "
    "away again, to see what remains":
        "Über der Streckgrenze bleibt das Material verformt. Die Last wird aufgebracht und "
        "wieder weggenommen, damit du siehst, was bleibt",
    "Stays stretched": "Bleibt gedehnt",
    "Permanent Stretch": "Bleibende Dehnung",
    "The material yields at the highest place and stretches by {}. When the load "
    "is gone, {} of the deflection stay.":
        "Das Material fließt an der höchsten Stelle und dehnt sich um {}. Ist die Last weg, "
        "bleiben {} der Durchbiegung.",
    "So much stretch can tear it.": "Bei so viel Dehnung kann es reißen.",
    "“{}” slides away or lifts off, because nothing but contact holds it. Fix it, "
    "press it on, or join it firmly to its neighbor.":
        "„{}“ rutscht weg oder hebt ab, weil es nur anliegt. Fixiere es, drücke es an "
        "oder verbinde es fest mit seinem Nachbarn.",
    "Sheet Metal": "Blech",
    "Install SheetMetal": "SheetMetal installieren",
    "The sheet metal tools come from the free addon SheetMetal":
        "Die Blechwerkzeuge kommen aus dem freien Addon SheetMetal",
    "The sheet metal tools come from the free addon SheetMetal. In the Addon Manager, "
    "search for SheetMetal, install it and restart FreeCAD.":
        "Die Blechwerkzeuge kommen aus dem freien Addon SheetMetal. Suche im Addon-Manager nach "
        "SheetMetal, installiere es und starte FreeCAD neu.",
    "Open Addon Manager": "Addon-Manager öffnen",
    "Base Flange": "Basisblech",
    "A sheet from a sketch: a closed outline becomes a flat sheet, an open line a bent "
    "profile. Starts a sketch if there is none":
        "Ein Blech aus einer Skizze: Eine geschlossene Kontur wird ein ebenes Blech, eine offene "
        "Linie ein gebogenes Profil. Ohne Skizze beginnt eine neue",
    "Standard Profile": "Standardprofil",
    "Flat sheet, angle, channel, box and more by dimensions":
        "Tafel, Winkel, U-Profil, Kasten und mehr nach Maßen",
    "Convert to Sheet Metal": "In Blech umwandeln",
    "Make a sheet metal part from a solid body: pick the edges to bend and to open":
        "Aus einem Volumenkörper ein Blechteil machen: Kanten zum Biegen und zum Öffnen wählen",
    "Click a face of the body to convert.": "Klicke auf eine Fläche des Körpers.",
    "Edge Flange": "Lasche an Kante",
    "Bend up a wall at one or more edges": "An einer oder mehreren Kanten eine Wand hochbiegen",
    "Click an edge of the sheet. For several, select them with Ctrl or Cmd before the tool.":
        "Klicke auf eine Kante des Blechs. Für mehrere wähle sie vor dem Werkzeug mit Strg oder Cmd.",
    "Hem": "Umschlag",
    "Fold the edge over: flat, open or rolled": "Die Kante umlegen: flach, offen oder gerollt",
    "Click the edge to fold over.": "Klicke auf die Kante, die umgelegt wird.",
    "Extend Sheet": "Blech verlängern",
    "Make the sheet longer at an edge face": "Das Blech an einer Schmalseite verlängern",
    "Click the narrow face at the edge of the sheet.":
        "Klicke auf die schmale Fläche am Rand des Blechs.",
    "Tab": "Ansatz",
    "Add material in the plane of the sheet from a sketch":
        "Aus einer Skizze Material in der Blechebene anfügen",
    "Sketched Bend": "Skizzierte Biegung",
    "Bend the sheet along a line that you draw on it":
        "Das Blech an einer Linie biegen, die du daraufzeichnest",
    "Cutout": "Ausschnitt",
    "Cut a sketch through the sheet, at right angles to it":
        "Eine Skizze senkrecht durch das Blech schneiden",
    "Cutout over Bends": "Ausschnitt über Biegungen",
    "Cut a sketch that runs around the bends of the sheet":
        "Eine Skizze ausschneiden, die um die Biegungen herumläuft",
    "Forming Tool": "Formwerkzeug",
    "Stamp the shape of another body into the sheet":
        "Die Form eines anderen Körpers in das Blech prägen",
    "Click a face of the sheet, then hold Ctrl or Cmd and click a face of the tool body.":
        "Klicke auf eine Fläche des Blechs, dann mit Strg oder Cmd auf eine Fläche des Werkzeugs.",
    "Corner Relief": "Eckfreistich",
    "Cut free the corner where two bends meet":
        "Die Ecke freischneiden, an der sich zwei Biegungen treffen",
    "Click an edge of one bend, then hold Ctrl or Cmd and click one of the other.":
        "Klicke auf eine Kante der einen Biegung, dann mit Strg oder Cmd auf eine der anderen.",
    "Relief at a Corner": "Ecke freischneiden",
    "Cut free a corner of a solid before it is bent":
        "Eine Körperecke freischneiden, bevor gebogen wird",
    "Click the corner point.": "Klicke auf den Eckpunkt.",
    "Rip": "Schlitz",
    "Open an edge where two walls meet": "Eine Kante öffnen, an der zwei Wände zusammenstoßen",
    "Click the edge to open.": "Klicke auf die Kante, die geöffnet wird.",
    "Bend an Edge": "Kante biegen",
    "Turn a sharp edge into a bend with a radius": "Aus einer scharfen Kante eine Biegung machen",
    "Click the sharp edge.": "Klicke auf die scharfe Kante.",
    "Click a flat face of the sheet to sketch on.":
        "Klicke auf eine ebene Fläche des Blechs, um darauf zu skizzieren.",
    "The sketch has to lie on a flat face of the sheet.":
        "Die Skizze muss auf einer ebenen Fläche des Blechs liegen.",
    "This sketch does not fit the tool.": "Diese Skizze passt nicht zum Werkzeug.",
    "Flat Pattern": "Abwicklung",
    "Show the part unfolded, up to date with all changes. Click again to see it folded":
        "Das Teil abgewickelt zeigen, mit allen Änderungen. Noch ein Klick zeigt es gebogen",
    "K-Factor and Bend Lines": "K-Faktor und Biegelinien",
    "Settings of the flat pattern: K-factor or material table, bend lines and their angles":
        "Einstellungen der Abwicklung: K-Faktor oder Materialtabelle, Biegelinien und Winkel",
    "Save DXF": "DXF speichern",
    "Save the flat pattern for cutting, with a layer each for outline, cutouts and bend lines":
        "Die Abwicklung zum Schneiden speichern, mit je einer Ebene für Kontur, Ausschnitte und "
        "Biegelinien",
    "The part has no flat face.": "Das Teil hat keine ebene Fläche.",
    "The part cannot be unfolded. It needs the same thickness everywhere and "
    "an open seam where walls meet.":
        "Das Teil lässt sich nicht abwickeln. Es braucht überall dieselbe Dicke und eine offene "
        "Naht, wo Wände zusammenstoßen.",
    "There is no sheet metal part yet.": "Es gibt noch kein Blechteil.",
    "Blank {} × {} mm, {} mm thick, K-factor {}": "Zuschnitt {} × {} mm, {} mm dick, K-Faktor {}",
    "Saved: {}": "Gespeichert: {}",
    # Robots
    "Robot": "Roboter",
    "New Robot": "Neuer Roboter",
    "Set Up": "Einrichten",
    "Set Up…": "Einrichten…",
    "Set Up the Robot": "Roboter einrichten",
    "SCARA": "SCARA",
    "5 Axes": "5 Achsen",
    "6 Axes": "6 Achsen",
    "First arm": "Erster Arm",
    "Second arm": "Zweiter Arm",
    "Stroke": "Hub", "Height": "Höhe",
    "Gripper length": "Greiferlänge",
    "Height of the shoulder": "Höhe der Schulter",
    "Upper arm": "Oberarm",
    "Forearm": "Unterarm",
    "Wrist to flange": "Handgelenk bis Flansch",
    "Shoulder offset": "Versatz der Schulter",
    "Elbow offset": "Versatz des Ellbogens",
    "Point (PTP)": "Punkt (PTP)",
    "Line (LIN)": "Linie (LIN)",
    "Arc (CIRC)": "Bogen (CIRC)",
    "Wait": "Warten",
    "Open Gripper": "Greifer öffnen",
    "Close Gripper": "Greifer schließen",
    "Home Position": "Grundstellung",
    "Run Program": "Programm abspielen",
    "World": "Welt",
    "Tool": "Werkzeug",
    "Foot": "Fuß",
    "Axis {}": "Achse {}",
    "Robot Program": "Roboterprogramm",
    "A SCARA, an arm with 5 or 6 axes, or an assembly as a robot":
        "Ein SCARA, ein Arm mit 5 oder 6 Achsen oder eine Baugruppe als Roboter",
    "Sizes, limits and speeds of the axes, and the tool":
        "Maße, Grenzen und Geschwindigkeiten der Achsen und das Werkzeug",
    "PTP: a point that all axes reach together, on the fastest way":
        "PTP: ein Punkt, den alle Achsen gemeinsam erreichen, auf dem schnellsten Weg",
    "LIN: the tool moves on a straight line to where the robot is now":
        "LIN: Das Werkzeug fährt auf einer geraden Linie dorthin, wo der Roboter jetzt steht",
    "CIRC: an arc. Click once at a place on the arc and again at its end":
        "CIRC: ein Bogen. Klicke einmal an einer Stelle auf dem Bogen und noch einmal an seinem Ende",
    "The robot waits at this point of the program":
        "Der Roboter wartet an dieser Stelle des Programms",
    "The gripper takes the part at the tool and carries it":
        "Der Greifer nimmt das Teil am Werkzeug und trägt es mit",
    "The gripper lets go of its part": "Der Greifer lässt sein Teil los",
    "Run the robot's program or pause it": "Das Programm des Roboters abspielen oder anhalten",
    "Back to the home position": "Zurück in die Grundstellung",
    "“{}” and “{}” need a mate that leaves one movement: Concentric with Coincident, Hinge or Slider.":
        "„{}“ und „{}“ brauchen eine Verknüpfung, die genau eine Bewegung lässt: Konzentrisch mit Deckungsgleich, Scharnier oder Schieber.",
    "The mates form a closed loop. A robot needs parts that follow one another.":
        "Die Verknüpfungen bilden einen geschlossenen Kreis. Ein Roboter braucht Teile, die aufeinander folgen.",
    "A robot needs at least two mates that turn or slide, one after the other, beginning at the fixed part.":
        "Ein Roboter braucht mindestens zwei Verknüpfungen nacheinander, die drehen oder schieben, vom festen Teil aus.",
    "The robot cannot reach further there.": "Weiter kommt der Roboter dort nicht.",
    "With its {} axes the robot cannot turn the tool this way.":
        "Mit seinen {} Achsen kann der Roboter das Werkzeug so nicht drehen.",
    "{}: {} is at its limit.": "{}: {} ist am Anschlag.",
    "{}: the point does not fit this robot.": "{}: Der Punkt passt nicht zu diesem Roboter.",
    "{}: slower than wanted, because {} cannot turn faster.":
        "{}: langsamer als gewünscht, weil {} nicht schneller drehen kann.",
    "{}: the way there leaves the reach of the robot. Use a point move (PTP) or another way.":
        "{}: Der Weg dorthin verlässt die Reichweite des Roboters. Nimm eine Punktbewegung (PTP) oder einen anderen Weg.",
    "{}: the arm would have to flip over on the way. Use a point move (PTP) or bend the wrist a little.":
        "{}: Der Arm müsste unterwegs umschlagen. Nimm eine Punktbewegung (PTP) oder knicke das Handgelenk etwas.",
    "{}: the three places of the arc are in one line.":
        "{}: Die drei Stellen des Bogens liegen auf einer Linie.",
    "Sizes": "Maße",
    "Axes": "Achsen",
    "From": "Von",
    "To": "Bis",
    "Highest speed": "Höchste Geschwindigkeit",
    "Tool (TCP), seen from the flange": "Werkzeug (TCP), vom Flansch aus",
    "Choose a robot": "Roboter wählen",
    "Use the assembly as a robot": "Baugruppe als Roboter nehmen",
    "Its mates become the axes, from the fixed part to the tool":
        "Ihre Verknüpfungen werden zu Achsen, vom festen Teil bis zum Werkzeug",
    "Move by hand": "Von Hand verfahren",
    "Turn one axis at a time": "Eine Achse nach der anderen bewegen",
    "Space": "Raum",
    "Move the tool straight, or turn it on the spot":
        "Das Werkzeug gerade verfahren oder auf der Stelle drehen",
    "Whose X, Y and Z the tool follows": "Wessen X, Y und Z das Werkzeug folgt",
    "How far one click goes. Hold the button to keep moving":
        "Wie weit ein Klick geht. Halte die Taste, um weiterzufahren",
    "Home": "Grundstellung",
    "Set as Home": "Als Grundstellung",
    "The position now becomes the home position":
        "Die jetzige Stellung wird zur Grundstellung",
    "Program": "Programm",
    "Rounding": "Überschleifen",
    "Rounding: the robot passes the point at this distance without stopping. 0 stops exactly there":
        "Überschleifen: Der Roboter fährt in diesem Abstand am Punkt vorbei, ohne zu halten. Bei 0 hält er genau dort",
    "Go There": "Hinfahren",
    "The robot goes to this point": "Der Roboter fährt zu diesem Punkt",
    "Teach Again": "Neu teachen",
    "The point moves to where the robot is now":
        "Der Punkt kommt dorthin, wo der Roboter jetzt steht",
    "Earlier": "Früher",
    "Later": "Später",
    "Run": "Abspielen",
    "Again and again": "Immer wieder",
    "Pace of the playback": "Tempo beim Abspielen",
    "Now move to the end of the arc and click CIRC again.":
        "Fahre jetzt ans Ende des Bogens und klicke noch einmal auf CIRC.",
    "A part of the robot is missing. Undo brings it back.":
        "Ein Teil des Roboters fehlt. Rückgängig holt es zurück.",
    "Sizes, limits and the tool can be changed afterwards.":
        "Maße, Grenzen und Werkzeug lassen sich danach ändern.",
    "Move the robot to a place and keep it with PTP. The next ones with PTP or LIN.":
        "Fahre den Roboter an eine Stelle und speichere sie mit PTP. Die nächsten mit PTP oder LIN.",
    "Pause": "Pause",
    "Cycle time about {}": "Taktzeit etwa {}",
    "By Mouse": "Mit der Maus",
    "Axes by Mouse": "Achsen mit der Maus",
    "Take a link of the robot in the 3D view and pull: its axis turns or slides":
        "Fasse ein Glied des Roboters in der 3D-Ansicht an und zieh daran: Seine Achse dreht oder schiebt sich",
    "Take a link of the robot in the 3D view and pull: its axis turns or slides. Shift goes in fine steps, Esc puts it back":
        "Fasse ein Glied des Roboters in der 3D-Ansicht an und zieh daran: Seine Achse dreht oder schiebt sich. Mit Umschalt geht es fein, Esc stellt sie zurück",
    "Turn this axis with the ring in the view": "Diese Achse am Ring in der Ansicht bewegen",
    "Move {} Here": "{} hierher",
    "Limit": "Grenze", "Close": "Schließen",
    "Collisions": "Kollisionen",
    "Camera": "Kamera",
    "Photo": "Foto",
    "Photo {}": "Foto {}",
    "Put a camera on the robot, or set it up": "Eine Kamera an den Roboter setzen oder einrichten",
    "The robot stops and takes a picture with its camera":
        "Der Roboter hält an und nimmt mit seiner Kamera ein Bild auf",
    "Set Up the Camera": "Kamera einrichten",
    "Place, seen from the flange": "Lage, vom Flansch aus gesehen",
    "Picture": "Bild",
    "Angle of view": "Bildwinkel",
    "The angle between the left and the right edge of the picture":
        "Der Winkel zwischen linkem und rechtem Bildrand",
    "Pixels": "Pixel",
    "Working distance": "Arbeitsabstand",
    "Sees {} × {} at a distance of {}, {} per pixel.":
        "Sieht {} × {} in {} Abstand, {} je Pixel.",
    "Take a photo, wait, or open and close the gripper":
        "Foto aufnehmen, warten oder den Greifer öffnen und schließen",
    "Place, angle of view and pixels of the camera": "Lage, Bildwinkel und Pixel der Kamera",
    "Remove the camera": "Kamera entfernen",
    "Put a Camera on the Robot": "Kamera an den Roboter setzen",
    "Beside the gripper; its picture appears over the 3D view":
        "Neben den Greifer. Ihr Bild erscheint über der 3D-Ansicht",
    "Save Picture…": "Bild speichern…",
    "Save Picture": "Bild speichern",
    "What the camera sees now, with all its pixels":
        "Was die Kamera gerade sieht, in voller Auflösung",
    "Save All Photos…": "Alle Fotos speichern…",
    "Save All Photos": "Alle Fotos speichern",
    "The photos that the program takes, and where the camera was for each of them":
        "Die Fotos aus dem Programm und die Lage der Kamera bei jedem Foto",
    "The picture could not be saved.": "Das Bild konnte nicht gespeichert werden.",
    "Tell where the robot, or the part in its gripper, hits something":
        "Zeigt, wo der Roboter oder das Teil im Greifer anstößt",
    "Looking for collisions: {} %": "Kollisionen werden gesucht: {} %",
    "{}, {}: “{}” hits “{}”.": "{}, {}: „{}“ stößt an „{}“.",
    "“{}” hits “{}”.": "„{}“ stößt an „{}“.",
    "Wind Tunnel": "Windkanal", "Inlet": "Einlass", "Outlet": "Auslass",
    "How air or a liquid flows around the part, or through it":
        "Wie Luft oder eine Flüssigkeit um das Teil oder hindurch strömt",
    "See how air or a liquid flows around the part, or through it, in color and moving":
        "Farbig und bewegt sehen, wie Luft oder eine Flüssigkeit um das Teil oder hindurch strömt",
    "What flows?": "Was strömt?", "Where does it flow?": "Wo strömt es?",
    "Around the part": "Um das Teil", "Through the part": "Durch das Teil",
    "Towards {}": "Nach {}", "{} km/h": "{} km/h", "{} in the inlet": "{} im Einlass",
    "Switch between the speed and the amount per minute":
        "Zwischen Geschwindigkeit und Menge pro Minute wechseln",
    "Air, 20 °C": "Luft, 20 °C", "Water, 20 °C": "Wasser, 20 °C",
    "Hydraulic oil HLP 46, 40 °C": "Hydrauliköl HLP 46, 40 °C",
    "Top speed": "Höchsttempo", "Eddies": "Wirbel", "Force of the flow": "Kraft der Strömung",
    "Following the flow": "Strömung wird verfolgt",
    "Click the flat face around the opening, for example the ring at the end of a pipe.":
        "Klicke die ebene Fläche um die Öffnung an, zum Beispiel den Ring am Rohrende.",
    "Add an inlet: click the flat face around the opening.":
        "Füge einen Einlass hinzu: Klicke die ebene Fläche um die Öffnung an.",
    "Add an outlet: click the flat face around the opening.":
        "Füge einen Auslass hinzu: Klicke die ebene Fläche um die Öffnung an.",
    "An inlet or outlet has lost its opening. Set it again.":
        "Ein Einlass oder Auslass hat seine Öffnung verloren. Setze ihn neu.",
    "An inlet or outlet does not lead into the part.":
        "Ein Einlass oder Auslass führt nicht in das Teil hinein.",
    "The inlet and the outlet are not connected inside of the part.":
        "Einlass und Auslass sind im Teil nicht verbunden.",
    "The part has another opening. Mark every opening as an inlet or an outlet.":
        "Das Teil hat noch eine Öffnung. Markiere jede Öffnung als Einlass oder Auslass.",
    "The calculation of the flow did not settle. Try a finer or coarser setting.":
        "Die Strömungsberechnung kam nicht zur Ruhe. Versuche es feiner oder gröber.",
    "Nothing gets from the inlet to the outlet, or the way is narrower than the boxes of the "
    "calculation. Try “Fine”.":
        "Vom Einlass kommt nichts zum Auslass, oder der Weg ist enger als die Kästchen der "
        "Berechnung. Versuche „Fein“.",
    "On the way through, {} of pressure are lost, at {} per minute. That takes {}.":
        "Auf dem Weg gehen {} Druck verloren, bei {} pro Minute. Das kostet {} Leistung.",
    "The flow is smooth (laminar).": "Die Strömung ist glatt (laminar).",
    "The flow is turbulent.": "Die Strömung ist turbulent.",
    "The narrowest opening is only {} boxes wide, so this is a rough estimate. Try “Fine”.":
        "Die engste Öffnung ist nur {} Kästchen breit, das ist also grob geschätzt. "
        "Versuche „Fein“.",
    "The flow pushes with {}. Drag coefficient {} for the {} that face it.":
        "Die Strömung drückt mit {}. cw-Wert {} bei {} Stirnfläche.",
    "Across the flow it pushes with {}.": "Quer zur Strömung drückt sie mit {}.",
    "Above about {} air is compressed, which is not taken into account.":
        "Über etwa {} wird Luft zusammengedrückt. Das ist nicht berücksichtigt.",
    "{} of {}, tool at {}": "{} von {}, Werkzeug mit {}",
    "3D Print": "3D-Druck", "Print Check": "Druck-Check", "Print Position": "Drucklage",
    "Nylon (PA)": "Nylon (PA)", "Printer": "Drucker", "Nozzle {}": "Düse {}",
    "Layer height": "Schichthöhe",
    "Finds what a filament printer cannot make well, and leads you from spot to spot":
        "Findet, was ein Filamentdrucker nicht gut kann, und führt dich von Stelle zu Stelle",
    "Previous Spot": "Vorige Stelle", "Back to the spot before": "Zurück zur Stelle davor",
    "Next Spot": "Nächste Stelle",
    "On to the next spot that should be changed":
        "Weiter zur nächsten Stelle, die geändert werden sollte",
    "Repair": "Beheben",
    "Changes the model at this spot, if there is a clear way":
        "Ändert das Modell an dieser Stelle, wenn es einen eindeutigen Weg gibt",
    "Best Position": "Beste Lage",
    "Lay the part down so that it needs the fewest supports":
        "Das Teil so hinlegen, dass es am wenigsten Stützen braucht",
    "Face on the Bed": "Fläche aufs Druckbett",
    "The selected flat face lies on the bed of the printer":
        "Die gewählte ebene Fläche liegt auf dem Druckbett",
    "Save for Slicer": "Für Slicer speichern",
    "3MF or STL, the way the part lies on the bed": "3MF oder STL, so wie das Teil auf dem Bett liegt",
    "How does it lie on the bed?": "Wie liegt es auf dem Bett?",
    "Lay it like that": "So hinlegen", "Selected face down": "Gewählte Fläche nach unten",
    "Click a flat face of the part first: it will lie on the bed":
        "Klicke zuerst eine ebene Fläche des Teils an: Sie liegt dann auf dem Bett",
    "{} up": "{} oben", "At an angle": "Schräg",
    "The direction of the part that points upwards on the printer":
        "Die Richtung des Teils, die im Drucker nach oben zeigt",
    "Check the Print": "Druck prüfen", "Go through it": "Durchgehen",
    "Previous spot": "Vorige Stelle", "Next spot": "Nächste Stelle",
    "Fine as it is": "Passt so", "Does not mention this spot again":
        "Diese Stelle wird nicht mehr gemeldet",
    "Open the feature": "Feature öffnen",
    "Opens the feature that made this face, to change it":
        "Öffnet das Feature, das diese Fläche erzeugt hat, um es zu ändern",
    "Show all": "Alle zeigen", "For the slicer": "Für den Slicer",
    "Save 3MF or STL": "3MF oder STL speichern",
    "Saves the part the way it lies on the bed": "Speichert das Teil so, wie es auf dem Bett liegt",
    "There is no part to check yet.": "Es gibt noch kein Teil zum Prüfen.",
    "The shape of this part could not be read. Evaluate > Check may show what is wrong with it.":
        "Die Form dieses Teils ließ sich nicht lesen. Evaluieren > Prüfen zeigt vielleicht, "
        "was daran nicht stimmt.",
    "Done: {}. Ctrl+Z takes it back.": "Erledigt: {}. Strg+Z (Mac: Cmd+Z) nimmt es zurück.",
    "The feature was not found. Look for it in the model tree.":
        "Das Feature wurde nicht gefunden. Suche es im Modellbaum.",
    "Looks for overhangs, bridges, thin walls, small holes, tight gaps and a poor stand, and "
    "leads you from spot to spot.":
        "Sucht Überhänge, Brücken, dünne Wände, kleine Löcher, enge Spalte und schlechten Stand "
        "und führt dich von Stelle zu Stelle.",
    "The part has changed since the last check.":
        "Das Teil hat sich seit der letzten Prüfung geändert.",
    "Ready to print.": "Bereit zum Drucken.", "Nothing left to change.": "Nichts mehr zu ändern.",
    "{} × must be changed": "{} × ändern", "{} × better changed": "{} × besser ändern",
    "As it is, {} would need supports.": "So müssten {} gestützt werden.",
    "The blue plate is the bed of the printer.": "Die blaue Platte ist das Druckbett.",
    "There is a better way: laid down differently, it needs no supports.":
        "Es geht besser: Anders hingelegt braucht es keine Stützen.",
    "There is a better way: laid down differently, it needs {} % less supports.":
        "Es geht besser: Anders hingelegt braucht es {} % weniger Stützen.",
    "There is a better way: laid down differently, it stands more firmly.":
        "Es geht besser: Anders hingelegt steht es sicherer.",
    "The bottom edge is rounded": "Die Unterkante ist verrundet",
    "The recess around a hole faces down": "Die Senkung um ein Loch zeigt nach unten",
    "Sticks out {} with nothing below": "Ragt {} frei heraus",
    "Leans over too far, by about {}°": "Hängt zu stark über, etwa {}°",
    "A bridge of {} is too long": "Eine Brücke von {} ist zu lang",
    "A round ceiling, {} wide": "Eine runde Decke, {} breit",
    "{} too tight for “{}”": "{} zu eng für „{}“",
    "Only {} of play to “{}”": "Nur {} Spiel zu „{}“",
    "Stands on only {}": "Steht auf nur {}",
    "Wall only {} thick": "Wand nur {} dick", "Floor only {} thick": "Boden nur {} dick",
    "Gap of only {}": "Spalt von nur {}", "Hole only {} wide": "Loch nur {} weit",
    "Pin only {} thick": "Zapfen nur {} dick", "The part tips over": "Das Teil kippt um",
    "The first layers of a rounding hang in the air. A 45° chamfer prints cleanly.":
        "Die ersten Schichten einer Verrundung hängen in der Luft. Eine 45°-Fase druckt sauber.",
    "Close the hole with a skin of one layer ({}) and pierce it after printing, or turn the "
    "part over.":
        "Verschließe das Loch mit einer Haut von einer Schicht ({}) und durchstoße sie nach dem "
        "Druck, oder dreh das Teil um.",
    "Put a 45° chamfer below it, or print it with supports.":
        "Setz eine 45°-Fase darunter, oder drucke es mit Stützen.",
    "Up to {}° from the vertical works with this material. Make it steeper, or print it with "
    "supports.":
        "Bis {}° von der Senkrechten geht es mit diesem Material. Mach es steiler, oder drucke es "
        "mit Stützen.",
    "Up to {} works with this material. Shorten it, put chamfers below its ends, or print it "
    "with supports.":
        "Bis {} geht es mit diesem Material. Verkürze sie, setz Fasen unter ihre Enden, oder "
        "drucke sie mit Stützen.",
    "The top of a lying hole sags. Give it a pointed roof like a drop, or turn the part.":
        "Oben hängt ein liegendes Loch durch. Gib ihm ein spitzes Dach wie bei einem Tropfen, oder "
        "dreh das Teil.",
    "Make it {}, so that three lines fit side by side.":
        "Mach {} daraus, dann passen drei Bahnen nebeneinander.",
    "Make it {}, that is five layers.": "Mach {} daraus, das sind fünf Schichten.",
    "The two sides fuse. Leave at least {}.":
        "Die beiden Seiten verschmelzen. Lass mindestens {} Platz.",
    "Small holes come out too narrow or closed. Make it {}, or drill it afterwards.":
        "Kleine Löcher werden zu eng oder gehen zu. Mach {} daraus, oder bohre es nachher auf.",
    "Thin pins break off easily. Make it {}, or put in a metal pin.":
        "Dünne Zapfen brechen leicht ab. Mach {} daraus, oder setz einen Metallstift ein.",
    "Printed parts need about {} of play on the diameter to move.":
        "Gedruckte Teile brauchen etwa {} Spiel im Durchmesser, damit sie sich bewegen.",
    "Its weight is not above the place it stands on. Lay it down differently.":
        "Sein Gewicht liegt nicht über der Stelle, auf der es steht. Leg es anders hin.",
    "It can come loose while printing. Lay it down differently, or print it with a brim.":
        "Es kann sich beim Drucken lösen. Leg es anders hin, oder drucke es mit Brim (Rand).",
    "Change to {}": "Auf {} ändern", "Chamfer instead of rounding": "Fase statt Rundung",
    "Chamfer of {} below it": "Fase von {} darunter",
    "That did not work by itself here, and nothing was changed. Please change it in the feature "
    "or sketch.":
        "Das ging hier nicht von selbst, und nichts wurde geändert. Bitte ändere es im Feature "
        "oder in der Skizze.",
    # Stacking cell and standard parts
    "Conveyor Belt": "Förderband",
    "Light Barrier": "Lichtschranke",
    "Camera on a Stand": "Kamera am Ständer",
    "Carrier": "Träger",
    "Cover over a Belt": "Haube über dem Band",
    "Change Sizes": "Maße ändern",
    "Robot: speed up and down": "Roboter: Tempo auf und ab",
    "Parts slip in the gripper by up to": "Teile verrutschen beim Greifen bis",
    "Robot: repeats a place to within": "Roboter: Wiederholgenauigkeit ±",
    "Cameras: noise": "Kameras: Bildrauschen",
    "Start number for chance": "Startzahl für den Zufall",
    "Log": "Protokoll",
    "Layer": "Lage",
    "Fastest axis": "Schnellste Achse",
    "Event": "Ereignis",
    "Events": "Ereignisse",
    "angle": "Winkel",
    "Parts": "Teile",
    "Cycle": "Takt",
    "Tool, highest": "Werkzeug, höchstens",
    "Tool, mean": "Werkzeug, im Mittel",
    "of its limit": "ihrer Grenze",
    "Speeds": "Geschwindigkeiten",
    "Time": "Zeit",
    "Seen": "Gesehen",
    "Pick": "Greifen",
    "Place": "Ablegen",
    "Correction pick": "Korrektur Greifen",
    "Correction place": "Korrektur Ablage",
    "Offset": "Abweichung",
    "Write a log after each run": "Nach jedem Lauf Protokoll schreiben",
    "Three tables in a folder beside the saved document: parts with corrections, speeds over time, and events":
        "Drei Tabellen in einem Ordner neben dem gespeicherten Dokument: Teile mit Korrekturen, Geschwindigkeiten über der Zeit und Ereignisse",
    "Save Log…": "Protokoll speichern…",
    "Save Log": "Protokoll speichern",
    "There are no camera pictures on this computer.":
        "Auf diesem Computer gibt es keine Kamerabilder.",
    "The log could not be written.": "Das Protokoll konnte nicht geschrieben werden.",
    "{} for each part.": "{} je Teil.",
    "Log: {}": "Protokoll: {}",
    "Cameras and robot at work: {} %": "Kameras und Roboter arbeiten: {} %",
    "Width of the belt": "Breite des Bands",
    "Height of the belt": "Höhe des Bands",
    "Height of the lens": "Höhe des Objektivs",
    "A belt in your sizes": "Ein Band in deinen Maßen",
    "A sensor across a belt": "Ein Sensor quer über ein Band",
    "A fixed camera that looks down": "Eine feste Kamera, die nach unten schaut",
    "A plate that carries parts on a belt": "Eine Platte, die Teile auf einem Band trägt",
    "A tunnel over a belt": "Ein Tunnel über einem Band",
    "New sizes for the selected standard part": "Neue Maße für das gewählte Standardteil",
    "Mesh": "Netz", "Radiation": "Abstrahlung", "Heat Source Inside": "Wärmequelle im Teil",
    "Check mesh": "Netz prüfen", "Finer Mesh": "Feineres Netz", "Sliding Support": "Gleitlager",
    "Bearing": "Lager", "Elastic Support": "Federnde Auflage",
    "Given Movement": "Vorgegebener Weg", "Torque": "Drehmoment", "Bearing Load": "Lagerlast",
    "Remote Force": "Entfernte Kraft", "Weight": "Gewicht", "Rotation": "Drehzahl",
    "Open in FEM": "In FEM öffnen", "Guided Simulation": "Geführte Simulation",
    "Analysis": "Analyse", "Beams and Shells": "Balken und Schalen", "Supports": "Lagerung",
    "Loads": "Lasten", "Electric and Flow": "Elektrik und Strömung", "Solver": "Löser",
    "Equations": "Gleichungen", "Solver Settings": "Löser einstellen", "Filters": "Filter",
    "Curves": "Kurven", "Clipping Plane": "Schnittebene", "Solid Material": "Festes Material",
    "Fluid Material": "Flüssigkeit oder Gas", "Yielding Material": "Fließendes Material",
    "Reinforced Concrete": "Stahlbeton", "Material Editor": "Materialeditor",
    "Beam Section": "Balkenquerschnitt", "Beam Rotation": "Balkendrehung",
    "Shell Thickness": "Schalendicke", "Pipe Section": "Rohrabschnitt",
    "Rigid Body": "Starrer Körper", "Stays Flat": "Bleibt eben",
    "Local Directions": "Eigene Richtungen", "Firm Connection": "Feste Verbindung",
    "Force in a Section": "Kraft in einem Schnitt",
    "Temperature at the Start": "Temperatur am Anfang", "Heat Flux": "Wärmestrom",
    "Electric Potential": "Elektrisches Potential", "Current Density": "Stromdichte",
    "Charge Density": "Ladungsdichte", "Magnetization": "Magnetisierung",
    "Permittivity of Vacuum": "Permittivität des Vakuums",
    "Flow Velocity": "Strömungsgeschwindigkeit",
    "Flow Velocity at the Start": "Strömungsgeschwindigkeit am Anfang",
    "Pressure at the Start": "Druck am Anfang", "Mesh with Gmsh": "Netz mit Gmsh",
    "Mesh with Netgen": "Netz mit Netgen", "Boundary Layer": "Grenzschicht",
    "Mesh Group": "Netzgruppe", "Set of Nodes": "Gruppe von Knoten",
    "Set of Elements": "Gruppe von Elementen", "Mesh Info": "Angaben zum Netz",
    "Clear the Mesh": "Netz leeren", "Turn into a Surface Mesh": "In Oberflächennetz umwandeln",
    "Elasticity": "Elastizität", "Large Deformation": "Große Verformung",
    "Electrostatics": "Elektrostatik", "Electric Force": "Elektrische Kraft",
    "Magnetodynamics": "Magnetodynamik", "Magnetodynamics 2D": "Magnetodynamik 2D",
    "Direct Current": "Gleichstrom", "Flow": "Strömung", "Flux": "Fluss",
    "Show Result": "Ergebnis zeigen", "Delete Results": "Ergebnisse löschen",
    "Apply Changes at Once": "Änderungen sofort anwenden",
    "Prepare Result for Filters": "Ergebnis für Filter vorbereiten",
    "Show Deformation": "Verformung zeigen", "Section": "Schnitt", "Cut Away": "Wegschneiden",
    "Limit to a Range": "Auf Bereich begrenzen", "Contour Lines": "Höhenlinien",
    "Arrows": "Pfeile", "Own Formula": "Eigene Formel", "Branch": "Zweig",
    "Plane, Ball, Cylinder, Box": "Ebene, Kugel, Zylinder, Quader",
    "Values along a Line": "Werte entlang einer Linie", "Value at a Point": "Wert an einem Punkt",
    "Linearized Stresses": "Linearisierte Spannungen", "Diagram or Table": "Diagramm oder Tabelle",
    "Add Clipping Plane": "Schnittebene hinzufügen",
    "Remove Clipping Planes": "Schnittebenen entfernen",
    "The selected faces can slide, but not move at right angles. Also for symmetry":
        "Die gewählten Flächen können gleiten, aber nicht senkrecht dazu ausweichen. Auch für Symmetrie",
    "Holds a bore or a shaft outward, along or against turning":
        "Hält eine Bohrung oder Welle radial, längs oder gegen Verdrehen",
    "The selected faces rest on something that gives way":
        "Die gewählten Flächen liegen auf etwas, das nachgibt",
    "Moves the selected faces by a distance, or holds single directions":
        "Verschiebt die gewählten Flächen um einen Weg oder hält einzelne Richtungen",
    "Turns the selected faces around their axis": "Verdreht die gewählten Flächen um ihre Achse",
    "A shaft or bolt that presses on one half of a bore":
        "Eine Welle oder ein Bolzen, der auf eine Hälfte der Bohrung drückt",
    "A force and a moment that act away from the selected faces":
        "Eine Kraft und ein Moment, die entfernt von den gewählten Flächen angreifen",
    "The weight of the parts, or another acceleration":
        "Das Gewicht der Teile oder eine andere Beschleunigung",
    "The pull outward while everything turns around the axis of the selected face":
        "Die Fliehkraft, wenn sich alles um die Achse der gewählten Fläche dreht",
    "The selected faces radiate heat": "Die gewählten Flächen strahlen Wärme ab",
    "Heat that arises in the whole part, in watts": "Wärme, die im ganzen Teil entsteht, in Watt",
    "Smaller elements at the selected faces": "Kleinere Elemente an den gewählten Flächen",
    "Makes the mesh only and shows how good its elements are":
        "Erzeugt nur das Netz und zeigt, wie gut seine Elemente sind",
    "The same study in FreeCAD's own FEM workbench, with its solver and mesh":
        "Dieselbe Studie in FreeCADs eigenem FEM-Arbeitsbereich, mit dessen Löser und Netz",
    "Back to the panel that leads through a study":
        "Zurück zur Seitenleiste, die durch eine Studie führt",
    "Forces of the supports: {}.": "Kräfte der Lager: {}.",
    "Highest stress (von Mises)": "Höchste Spannung (von Mises)",
    "Made with FeatureFlow for FreeCAD, Gmsh and CalculiX. It does not replace the check by an engineer where people or property depend on the part.":
        "Erstellt mit FeatureFlow für FreeCAD, Gmsh und CalculiX. Der Bericht ersetzt nicht die "
        "Prüfung durch Fachleute, wenn Menschen oder Sachwerte vom Teil abhängen.",
    "direction {}": "Richtung {}", "{} times the load": "{}-fache Last",
    "Supports and loads": "Lagerung und Lasten", "Balance of forces": "Kräftebilanz",
    "{}: moment": "{}: Moment", "Firmly joined": "Fest verbunden",
    "Slides, cannot lift off": "Gleitet, hebt nicht ab",
    "Friction, can lift off": "Reibung, kann abheben",
    "No friction, can lift off": "Reibungsfrei, kann abheben",
    "Grips, can lift off": "Haftet, kann abheben", "No connection": "Keine Verbindung",
    "Welded, glued or screwed: the parts are one piece there":
        "Verschweißt, verklebt oder verschraubt: Die Teile sind dort ein Stück",
    "The faces slide on each other without friction but stay together. Calculated in one step":
        "Die Flächen gleiten reibungsfrei aufeinander, bleiben aber zusammen. Rechnet in einem Schritt",
    "The faces press, rub and open. For parts that only lie on each other":
        "Die Flächen drücken, reiben und öffnen sich. Für Teile, die nur aufeinander liegen",
    "Like friction, for greased faces": "Wie Reibung, für geschmierte Flächen",
    "The faces do not slip as long as they are pressed together, but they can open":
        "Die Flächen rutschen nicht, solange sie aufeinander drücken, können sich aber öffnen",
    "The parts do not feel each other": "Die Teile spüren einander nicht",
    "very good": "sehr gut", "good": "gut", "usable": "brauchbar", "poor": "schlecht",
    "Outward": "Radial", "Along": "Längs", "Turning": "Verdrehen", "Sideways": "Seitlich",
    "Direction": "Richtung", "Surroundings": "Umgebung",
    "Click a round face: its axis is needed.":
        "Klick eine runde Fläche an: Ihre Achse wird gebraucht.",
    "A bearing needs a round face, such as a bore or a shaft.":
        "Ein Lager braucht eine runde Fläche, zum Beispiel eine Bohrung oder Welle.",
    "A bearing load needs a round face, such as a bore.":
        "Eine Lagerlast braucht eine runde Fläche, zum Beispiel eine Bohrung.",
    "{} elements, {} nodes. Quality: {}.": "{} Elemente, {} Knoten. Qualität: {}.",
    "Shape from {} to 1, on average {} (1 is perfect). Largest aspect ratio {}, smallest angle {}°. {} poor elements.":
        "Form von {} bis 1, im Mittel {} (1 ist ideal). Größtes Seitenverhältnis {}, kleinster "
        "Winkel {}°. {} schlechte Elemente.",
    "Estimated error of the calculation: {} %.": "Geschätzter Fehler der Rechnung: {} %.",
    "FreeCAD's FEM has no study of this kind.": "FreeCADs FEM kennt diese Art von Studie nicht.",
    "There all parts are firmly joined.": "Dort sind alle Teile fest verbunden.",
    "Give the parts their materials again there.":
        "Gib den Teilen dort noch einmal ihre Materialien.",
    "It keeps rising: a sharp inner corner or the edge of a support. Only a rounding there gives a real value.":
        "Sie steigt immer weiter: eine scharfe Innenkante oder der Rand eines Lagers. Erst eine "
        "Rundung dort ergibt einen echten Wert.",
    "Use a finer mesh, or let it refine itself.":
        "Nimm ein feineres Netz oder lass es sich selbst verfeinern.",
    "Mesh refined, highest stress {} MPa.": "Netz verfeinert, höchste Spannung {} MPa.",
    "Not the same there, please set it again: {}.":
        "Dort anders, bitte neu festlegen: {}.",
    "At how many times the load thin parts give way to the side":
        "Bei dem Wievielfachen der Last dünne Teile seitlich ausweichen",
    "Number of elements by quality: poor at the left, perfect at the right":
        "Anzahl der Elemente nach Qualität: links schlecht, rechts ideal",
    "Refine the mesh until the result is steady":
        "Netz verfeinern, bis das Ergebnis stabil ist",
    "Calculates several times. The mesh gets finer where the error is large, until stress and deflection hardly change":
        "Rechnet mehrmals. Das Netz wird dort feiner, wo der Fehler groß ist, bis sich Spannung "
        "und Verformung kaum noch ändern",
    "How do the parts touch?": "Wie berühren sich die Teile?",
    "Different for each pair": "Je Paar verschieden", "Set each pair of parts": "Jedes Paar einstellen",
    "Bridge gaps up to": "Spalte überbrücken bis",
    "Parts that are this close count as touching, although there is a little air between them":
        "So nahe Teile gelten als berührend, obwohl etwas Luft dazwischen ist",
    "Size of the elements": "Größe der Elemente", "Further results": "Weitere Ergebnisse",
    "Edges of the elements": "Kanten der Elemente", "Look inside the part": "In das Teil hineinsehen",
    "Value": "Wert", "Click a place on the part to read its value":
        "Klick eine Stelle am Teil an, um den Wert abzulesen",
    "Report": "Bericht",
    "All inputs and results with a picture, as a page to print or pass on":
        "Alle Eingaben und Ergebnisse mit Bild, als Seite zum Drucken oder Weitergeben",
    "Show the parts in the model": "Teile im Modell zeigen", "Edge length": "Kantenlänge",
    "That is enough reserve against buckling. The stress has to be checked separately.":
        "Das ist genug Reserve gegen Knicken. Die Spannung muss getrennt geprüft werden.",
    "Click a place on the part.": "Klick eine Stelle am Teil an.",
    "Press fit: how much thicker the first part is at this face than it is drawn. Below 0 it leaves a gap":
        "Presspassung: um wie viel das erste Teil an dieser Fläche dicker ist als gezeichnet. "
        "Unter 0 bleibt ein Spalt",
    "Hide mesh": "Netz ausblenden", "It buckles at {} times the load.": "Es knickt bei {}-facher Last.",
    "So it does not carry this load.": "Diese Last trägt es also nicht.",
    "That is too little reserve: real parts are never quite straight, so 3 or more is usual.":
        "Das ist zu wenig Reserve: Echte Teile sind nie ganz gerade, üblich ist 3 oder mehr.",
    "More …": "Mehr …", "Elements per circle": "Elemente je Kreis", "1 pair": "1 Paar",
    "Show mesh": "Netz zeigen", "Held in this direction": "In dieser Richtung gehalten",
    "Held in this direction, at this distance from where it is":
        "In dieser Richtung gehalten, um diesen Weg verschoben",
    "It only buckles when the load acts the other way round, at {} times the load.":
        "Es knickt nur, wenn die Last andersherum wirkt, bei {}-facher Last.",
    "Elements with edges of about {}.": "Elemente mit Kanten von etwa {}.", "{} pairs": "{} Paare",
    "Where the force acts": "Wo die Kraft angreift", "Moment": "Moment", "Buckling": "Knicken",
    "“{}” can still {}. Hold it in this direction as well, or join it to another part.":
        "„{}“ kann sich noch {}. Halte es auch in dieser Richtung oder verbinde es mit einem anderen Teil.",
    "No buckling was found for this load. Does it press the part together?":
        "Für diese Last wurde kein Knicken gefunden. Drückt sie das Teil zusammen?",
    "The weight is already there.": "Das Gewicht ist schon dabei.",
    "turn around {}": "um {} drehen", "move along {}": "entlang {} bewegen",
    "Round {} with a finer mesh": "Runde {} mit feinerem Netz",
    "Largest Principal Stress": "Größte Hauptspannung",
    "Smallest Principal Stress": "Kleinste Hauptspannung",
    "Shear Stress (Tresca)": "Schubspannung (Tresca)", "Stress along X": "Spannung entlang X",
    "Stress along Y": "Spannung entlang Y", "Stress along Z": "Spannung entlang Z",
    "Shear Stress XY": "Schubspannung XY", "Shear Stress YZ": "Schubspannung YZ",
    "Shear Stress ZX": "Schubspannung ZX", "Movement along X": "Verschiebung entlang X",
    "Movement along Y": "Verschiebung entlang Y", "Movement along Z": "Verschiebung entlang Z",
    "Contact Pressure": "Kontaktdruck", "Error of the Mesh": "Fehler durch das Netz",
    "Mesh Quality": "Netzqualität",
    "Image Processing": "Bildverarbeitung",
    "Workpiece": "Werkstück",
    "Save Video…": "Video speichern…",
    "Save Video": "Video speichern",
    "Image Processing…": "Bildverarbeitung…",
    "Video": "Video",
    "The video could not be written.": "Das Video konnte nicht geschrieben werden.",
    "Looking for collisions…": "Suche nach Kollisionen…",
    "See step by step how the cameras find the parts, and put the steps together yourself":
        "Schritt für Schritt sehen, wie die Kameras die Teile finden, und die Schritte selbst zusammenstellen",
    "Video: {} %": "Video: {} %",
    "Video: {}": "Video: {}",
    "{}: “{}” hits “{}”.": "{}: „{}“ stößt an „{}“.",
    "Turned by": "Gedreht um",
    "It does not lie flat.": "Es liegt nicht flach.",
    "The belt is not level.": "Das Band liegt nicht waagrecht.",
    "Its light does not pass just above the belt: {} mm.":
        "Ihr Licht geht nicht knapp über das Band: {} mm.",
    "Part of the Picture": "Bildausschnitt",
    "Only this part of the picture counts from here on. Good when something else is at the edge.":
        "Ab hier zählt nur dieser Teil des Bildes. Gut, wenn am Rand etwas anderes zu sehen ist.",
    "Smooth": "Glätten",
    "Each pixel becomes the mean of its neighbors. That removes noise and small scratches, but makes edges softer.":
        "Jeder Bildpunkt wird zum Mittel seiner Nachbarn. Das entfernt Rauschen und kleine Kratzer, macht aber Kanten weicher.",
    "More Contrast": "Mehr Kontrast",
    "The darkest becomes black and the brightest white. Helps when the part and the belt look almost the same.":
        "Das Dunkelste wird schwarz, das Hellste weiß. Hilft, wenn Teil und Band fast gleich aussehen.",
    "Find Even Surfaces": "Gleichmäßige Flächen finden",
    "Neighboring places that are about equally bright become one surface. It begins in the middle of the picture, then always goes on with the brightest that is left.":
        "Benachbarte Stellen, die etwa gleich hell sind, werden eine Fläche. Es beginnt in der Bildmitte und geht dann immer mit dem Hellsten weiter, das noch übrig ist.",
    "Separate Bright and Dark": "Hell und Dunkel trennen",
    "Everything brighter, or darker, than a limit becomes a surface. Simple and good when the part stands out clearly from the belt.":
        "Alles, was heller oder dunkler als eine Grenze ist, wird eine Fläche. Einfach und gut, wenn sich das Teil klar vom Band abhebt.",
    "Fill Holes": "Löcher füllen",
    "Holes in a surface count as part of it. Without this, bores pull its middle aside.":
        "Löcher in einer Fläche zählen mit. Ohne diesen Schritt ziehen Bohrungen die Mitte zur Seite.",
    "Remove Small Spots": "Kleine Flecken entfernen",
    "Surfaces that are too small are dropped, and if you like those that touch the edge of the picture.":
        "Zu kleine Flächen fallen weg, auf Wunsch auch alle, die den Bildrand berühren.",
    "Choose the Surface": "Fläche auswählen",
    "Of all surfaces, one is the part. The safest way is by its size, which is known from the model.":
        "Von allen Flächen ist eine das Teil. Am sichersten geht das über die Größe, die aus dem Modell bekannt ist.",
    "Feel the Edges": "Kanten abtasten",
    "Short lines run across each of the four sides. On each of them, the edge is where the brightness is halfway between inside and outside. That is finer than one pixel.":
        "Kurze Linien laufen quer über jede der vier Seiten. Auf jeder liegt die Kante dort, wo die Helligkeit genau zwischen innen und außen ist. Das ist feiner als ein Bildpunkt.",
    "Straight Lines and Corners": "Geraden und Ecken",
    "A straight line goes through the points of each side. Points that are off, such as at a notch or some dirt, are left out. The four corners are where the lines cross.":
        "Durch die Punkte jeder Seite geht eine Gerade. Ausreißer, etwa an einer Kerbe oder an Schmutz, fallen weg. Wo sich die Geraden schneiden, sind die vier Ecken.",
    "Quick Position": "Schnelle Lage",
    "Takes middle and direction straight from the surface, without feeling the edges. Fast, but only to about one pixel. It replaces the two steps for edges and lines.":
        "Nimmt Mitte und Richtung direkt aus der Fläche, ohne die Kanten abzutasten. Schnell, aber nur auf etwa einen Bildpunkt genau. Ersetzt die beiden Schritte für Kanten und Geraden.",
    "Pixels to Millimeters": "Bildpunkte in Millimeter",
    "From the place of the camera and the height of the part, each pixel gets its place in the model. The result is X, Y and the angle for the robot. If the size does not fit, it is not the part.":
        "Aus dem Platz der Kamera und der Höhe des Teils bekommt jeder Bildpunkt seine Stelle im Modell. Heraus kommen X, Y und der Winkel für den Roboter. Passt die Größe nicht, ist es nicht das Teil.",
    "Improve the picture": "Bild verbessern",
    "Find the part": "Teil finden",
    "The picture is smoother now.": "Das Bild ist jetzt glatter.",
    "Middle and direction from the surface.": "Mitte und Richtung aus der Fläche.",
    "Too little is left of the picture.": "Vom Bild bleibt zu wenig übrig.",
    "The whole picture is equally bright.": "Das ganze Bild ist gleich hell.",
    "No surface is left. Change the limits of this step or of the ones before.":
        "Es bleibt keine Fläche übrig. Ändere die Grenzen in diesem Schritt oder in denen davor.",
    "No surface lies completely in the picture. Is the part as bright as what it lies on? Then another color, or the step “More Contrast”, helps.":
        "Keine Fläche liegt ganz im Bild. Ist das Teil so hell wie das, worauf es liegt? Dann hilft eine andere Farbe oder der Schritt „Mehr Kontrast“.",
    "No surface is as large as the part. The nearest is {} × {} mm.":
        "Keine Fläche ist so groß wie das Teil. Am nächsten kommt {} × {} mm.",
    "At one side, the edge is too weak: the brightness differs by only {}. Lower the difference it needs, or give the part another color.":
        "An einer Seite ist die Kante zu schwach: Die Helligkeit unterscheidet sich nur um {}. Verlange weniger Unterschied oder gib dem Teil eine andere Farbe.",
    "{} × {} mm were measured, but the part has {} × {} mm.":
        "Gemessen wurden {} × {} mm, das Teil hat aber {} × {} mm.",
    "There are no steps yet. Add some with “+”.":
        "Es gibt noch keine Schritte. Füge mit „+“ welche ein.",
    "The steps do not lead to a place yet. “Pixels to Millimeters” must be the last one.":
        "Die Schritte führen noch nicht zu einer Lage. „Bildpunkte in Millimeter“ muss der letzte sein.",
    "There were no holes.": "Es gab keine Löcher.",
    "X {} mm, Y {} mm, turned by {}°. Measured size: {} × {} mm.":
        "X {} mm, Y {} mm, gedreht um {}°. Gemessene Größe: {} × {} mm.",
    "Remove this step": "Diesen Schritt entfernen",
    "Cut off on the left": "Links abschneiden",
    "Cut off on the right": "Rechts abschneiden",
    "Cut off at the top": "Oben abschneiden",
    "Cut off at the bottom": "Unten abschneiden",
    "Becomes black": "Wird schwarz",
    "Becomes white": "Wird weiß",
    "Brightness may differ by": "Helligkeit darf abweichen um",
    "Find the limit automatically": "Grenze automatisch finden",
    "Limit, 0 is black and 255 white": "Grenze, 0 ist schwarz und 255 weiß",
    "The bright side is the part": "Das Helle ist das Teil",
    "Smallest surface": "Kleinste Fläche",
    "Also what touches the edge": "Auch, was den Rand berührt",
    "Take the one": "Nimm die",
    "Size may differ by": "Größe darf abweichen um",
    "Lines on each side": "Linien je Seite",
    "Look this far to both sides": "So weit nach beiden Seiten suchen",
    "An edge needs a difference of": "Eine Kante braucht Unterschied",
    "Leave out beyond": "Weglassen ab",
    "× usual": "× üblich",
    "Before this step, another one is missing, such as “{}”.":
        "Vor diesem Schritt fehlt ein anderer, zum Beispiel „{}“.",
    "{} × {} pixels are left.": "{} × {} Bildpunkte bleiben übrig.",
    "The brightness went from {} to {}, now from 0 to 255.":
        "Die Helligkeit ging von {} bis {}, jetzt von 0 bis 255.",
    "{} surfaces found, each in its own color.": "{} Flächen gefunden, jede in eigener Farbe.",
    "Limit at {}: {} surfaces.": "Grenze bei {}: {} Flächen.",
    "{} surfaces dropped, {} left.": "{} Flächen weggefallen, {} übrig.",
    "This is the part: about {} × {} mm.": "Das ist das Teil: etwa {} × {} mm.",
    "{} points on the edges. The brightness changes there by {}.":
        "{} Punkte auf den Kanten. Die Helligkeit springt dort um {}.",
    "Four lines and four corners. {} points were off and left out.":
        "Vier Geraden und vier Ecken. {} Ausreißer wurden weggelassen.",
    "The steps run from top to bottom. Click on one to see in the picture what it does. Pull it to move it.":
        "Die Schritte laufen von oben nach unten. Klicke einen an und sieh im Bild, was er macht. Zieh ihn, um ihn zu verschieben.",
    "Add Step": "Schritt einfügen",
    "Up": "Nach oben",
    "Down": "Nach unten",
    "Usual Steps": "Übliche Schritte",
    "Photo of the Model": "Foto vom Modell",
    "Lay It Down Differently": "Anders hinlegen",
    "{} pixels filled.": "{} Bildpunkte gefüllt.",
    "The parts lie as they do in the document":
        "Die Teile liegen so, wie sie im Dokument liegen",
    "that is as large as the part": "so groß wie das Teil",
    "that is the largest": "größte",
    "nearest to the middle": "nächste an der Mitte",
    "It does not get this far: step {} finds nothing.":
        "So weit kommt es nicht: Schritt {} findet nichts.",
    "In the model it really lies at X {}, Y {}, {}°. That is {} mm and {}° off.":
        "Im Modell liegt es wirklich bei X {}, Y {}, {}°. Das sind {} mm und {}° Abweichung.",
    "A flat part that the robot is to carry": "Ein flaches Teil, das der Roboter tragen soll",
    "This study needs the solver {}, which is not installed.":
        "Diese Studie braucht den Löser {}, der nicht installiert ist.",
    "With Homebrew, type this in the Terminal: {}":
        "Mit Homebrew gibst du dafür im Terminal ein: {}",
    "Download it from {}, then choose the program in FreeCAD's preferences under FEM.":
        "Lade ihn von {} herunter und wähle das Programm dann in FreeCADs Einstellungen unter FEM aus.",
    "{} runs": "{} läuft",
    "{} stands": "{} steht",
    "{}: interrupted": "{}: unterbrochen",
    "{}: pulled into its place": "{}: an den genauen Platz gezogen",
    "{}: photo": "{}: Foto",
    "{} taken": "{} gegriffen",
    "{} put down": "{} abgelegt",
    "Robot: speed on free ways": "Roboter: Tempo auf freien Wegen",
    "Run a Belt": "Band fahren",
    "The belt starts. It stops as soon as something interrupts the light barrier, or after a way. The next step begins at once; photos, picking and placing wait by themselves until the belt below stands.":
        "Das Band fährt los. Es hält, sobald etwas die Lichtschranke unterbricht, oder nach einer Strecke. Der nächste Schritt beginnt sofort. Foto, Greifen und Ablegen warten von selbst, bis das Band darunter steht.",
    "The robot takes what the camera has found, or what lies at a fixed place.":
        "Der Roboter nimmt, was die Kamera gefunden hat, oder was an einer festen Stelle liegt.",
    "The robot puts its part on what the camera has found, or at a fixed place. If something lies there already, the part comes on top of it. In a pattern each part gets the next place.":
        "Der Roboter legt sein Teil auf das, was die Kamera gefunden hat, oder an eine feste Stelle. Liegt dort schon etwas, kommt das Teil obendrauf. In einem Muster bekommt jedes Teil den nächsten Platz.",
    "Move": "Fahren",
    "The robot moves to where it was when this step was made.":
        "Der Roboter fährt dorthin, wo er stand, als dieser Schritt entstand.",
    "Nothing new begins for this time.": "So lange beginnt nichts Neues.",
    "Repeat": "Wiederholen",
    "All steps down to “End of the repetition” come several times.":
        "Alle Schritte bis „Ende der Wiederholung“ kommen mehrmals.",
    "End of the Repetition": "Ende der Wiederholung",
    "Sequence": "Ablauf",
    "Move on a line": "Auf gerader Linie fahren",
    "Move to a point": "Zu einem Punkt fahren",
    "{} does not find the thing in the picture.": "{} findet das Teil nicht im Bild.",
    "Nothing lies in the picture of {}.": "Im Bild von {} liegt nichts.",
    "The robot finds no place beside the picture of {}. Move the camera away, or make its angle smaller.":
        "Der Roboter findet keinen Platz neben dem Bild von {}. Rücke die Kamera weg oder mach ihren Bildwinkel kleiner.",
    "The robot does not reach this place, or not deep enough.":
        "Der Roboter erreicht diese Stelle nicht oder nicht tief genug.",
    "Nothing comes on {} any more that could reach the light barrier.":
        "Auf {} kommt nichts mehr, das die Lichtschranke erreichen könnte.",
    "{} has found nothing new since the last part was taken. Put a photo before.":
        "{} hat nichts Neues gefunden, seit das letzte Teil gegriffen wurde. Setze ein Foto davor.",
    "There is a part in the gripper already.": "Im Greifer ist schon ein Teil.",
    "There is nothing in the gripper.": "Im Greifer ist nichts.",
    "Nothing lies there that the robot could take.":
        "Dort liegt nichts, was der Roboter greifen könnte.",
    "The sequence is too long.": "Der Ablauf ist zu lang.",
    "What": "Was",
    "Put on": "Abgelegt auf",
    "Photo with {}": "Foto mit {}",
    "Wait {}": "{} warten",
    "Repeat {} times": "{}-mal wiederholen",
    "Choose a belt.": "Wähle ein Band.",
    "{} runs until {}": "{} läuft bis {}",
    "{} runs {}": "{} läuft {}",
    "where {} sees it": "nach Bild von {}",
    "on what {} sees": "nach Bild von {}",
    "Pick {}": "Greifen {}",
    "Place {}": "Ablegen {}",
    "Choose a camera.": "Wähle eine Kamera.",
    "Choose a light barrier.": "Wähle eine Lichtschranke.",
    "This light barrier stands at another belt.":
        "Diese Lichtschranke steht an einem anderen Band.",
    "This camera has taken no photo yet. Put a photo before this step.":
        "Diese Kamera hat noch kein Foto gemacht. Setze ein Foto vor diesen Schritt.",
    "There is nothing in the gripper yet.": "Im Greifer ist noch nichts.",
    "Take the place over from the robot again.": "Übernimm die Stelle noch einmal vom Roboter.",
    "Step {}: {}": "Schritt {}: {}",
    "Nothing comes on this belt. Choose what in the card above.":
        "Auf diesem Band kommt nichts. Wähle in der Karte darüber, was kommt.",
    "There is no repetition that could end here.":
        "Hier gibt es keine Wiederholung, die enden könnte.",
    "A pin pulls each thing into its place": "Ein Stift zieht jedes Teil an seinen Platz",
    "As soon as the belt stands. How far things lie off then is the play that is left.":
        "Sobald das Band steht. Wie weit die Teile dann noch danebenliegen, ist das Spiel, das bleibt.",
    "The belt runs the other way": "Das Band läuft andersherum",
    "On the Belts": "Auf den Bändern",
    "What comes on this belt, one after the other":
        "Was auf diesem Band kommt, eins nach dem anderen",
    "Speed, direction and how far things lie off":
        "Tempo, Richtung und wie weit die Teile danebenliegen",
    "Add": "Einfügen",
    "There is no belt yet. “+ Add” puts one before the robot.":
        "Es gibt noch kein Band. „+ Einfügen“ stellt eins vor den Roboter.",
    "Nothing": "Nichts",
    "Robot and Cameras": "Roboter und Kameras",
    "Run Sequence": "Ablauf starten",
    "How many times the whole sequence runs, from the first step on. This does not make stacks higher":
        "Wie oft der ganze Ablauf läuft, jedes Mal ab dem ersten Schritt. Stapel werden dadurch nicht höher",
    "Parts: {} in each run, {} in all.": "Teile: {} je Durchlauf, {} insgesamt.",
    "For higher stacks, raise the number of step {}, “{}”.":
        "Für höhere Stapel erhöhst du die Zahl in Schritt {}, „{}“.",
    "The stack is too high for this robot: it does not get over {} parts on top of each other. Stack fewer, or give the robot more stroke or reach at “Set Up…”.":
        "Der Stapel ist zu hoch für diesen Roboter: Über {} Teile aufeinander kommt er nicht hinweg. Stapele weniger oder gib dem Roboter unter „Einrichten…“ mehr Hub oder Reichweite.",
    "Pick and place: corrections from the middle of the picture, X and Y in mm and the angle. The offset in mm is how far the part lies from where it belongs":
        "Greifen und Ablegen: Korrekturen gegenüber der Bildmitte, X und Y in mm und der Winkel. Die Abweichung in mm ist, wie weit das Teil von seinem Platz entfernt liegt",
    "Speeds of the robot, and what is never quite exact":
        "Tempo des Roboters und was nie ganz genau ist",
    "The run as a video, from where you look at the model now":
        "Der Ablauf als Video, so wie du gerade auf das Modell schaust",
    "Largest offset {} and {}°.": "Größte Abweichung {} und {}°.",
    "Room between the things": "Abstand zwischen den Teilen",
    "Things lie off the middle by up to": "Teile liegen neben der Mitte bis",
    "Things lie turned by up to": "Teile liegen verdreht bis",
    "It does not stand across a belt.": "Sie steht nicht quer über einem Band.",
    "Too narrow: things that lie like that need {} mm.":
        "Zu schmal: Teile, die so liegen, brauchen {} mm.",
    "Way": "Strecke",
    "Beside it, X": "Daneben, X",
    "Beside it, Y": "Daneben, Y",
    "Pattern: places along X": "Muster: Plätze in X",
    "Pattern: places along Y": "Muster: Plätze in Y",
    "Distance along X": "Abstand in X",
    "Distance along Y": "Abstand in Y",
    "Times": "Wie oft",
    "Put the sequence together from steps: “+ Add Step”. They run from top to bottom. To stack parts, for example: run a belt, photo, pick, photo, place.":
        "Stell den Ablauf aus Schritten zusammen: „+ Schritt einfügen“. Sie laufen von oben nach unten. Zum Stapeln zum Beispiel: Band fahren, Foto, Greifen, Foto, Ablegen.",
    "Belt": "Band",
    "Until": "Bis",
    "Looks for": "Sucht",
    "Seen by": "Gesehen von",
    "it has gone a way": "eine Strecke gefahren ist",
    "what lies on top": "was obenauf liegt",
    "X": "X",
    "Y": "Y",
    "Floor, Z": "Boden, Z",
    "Take It Over From the Robot": "Vom Roboter übernehmen",
    "On a straight line": "Auf gerader Linie",
    "At a fixed place": "Feste Stelle",
    "A workpiece is on it": "Ein Werkstück liegt darauf",
    "Back to the steps that a new camera has": "Zurück zu den Schritten, die eine neue Kamera hat",
    "Use for All Cameras": "Für alle Kameras übernehmen",
    "A photo with another place and angle, as far as things may lie off on this belt":
        "Ein Foto mit anderer Lage und anderem Winkel, so weit die Teile auf diesem Band danebenliegen dürfen",
    "Nothing comes into the picture of this camera. Put a thing on the belt below it.":
        "Ins Bild dieser Kamera kommt nichts. Lege ein Teil auf das Band darunter.",
    "The gripper finds no place to hold “{}”: no even surface is large enough, and it is too thick to fit between the fingers. At “Set Up…” of the robot, you can change the room between the fingers.":
        "Der Greifer findet an „{}“ keine Stelle zum Greifen: Keine ebene Fläche ist groß genug, und zwischen die Finger passt es nicht. Den Abstand der Finger änderst du beim Roboter unter „Einrichten…“.",
    "The image processing of this camera finds rectangles only. In its window, “Usual Steps” suits it to the part.":
        "Die Bildverarbeitung dieser Kamera findet nur Rechtecke. In ihrem Fenster stellst du sie mit „Übliche Schritte“ auf das Teil ein.",
    "Find What Lies on It": "Finden, was darauf liegt",
    "The belt, or what the part lies on, is evenly bright. Whatever interrupts it becomes a surface, also something round that is bright in the middle and dark at the edge.":
        "Das Band, oder worauf das Teil sonst liegt, ist gleichmäßig hell. Was es unterbricht, wird zu einer Fläche, auch etwas Rundes, das in der Mitte hell und am Rand dunkel ist.",
    "Lay the Form over It": "Form darüberlegen",
    "The outline of the part is known from the model, as the camera sees it. It is laid over each surface and turned all the way round. Where it fits best, the part is.":
        "Der Umriss des Teils ist aus dem Modell bekannt, so wie die Kamera ihn sieht. Er wird über jede Fläche gelegt und ganz herum gedreht. Wo er am besten passt, liegt das Teil.",
    "Fit the Outline": "Umriss einpassen",
    "Short lines run across the outline and find the edge in the picture, finer than one pixel. The outline is moved and turned until it lies on them. Openings count, too, and tell which way the part points. The result is X, Y and the angle for the robot.":
        "Kurze Linien laufen quer über den Umriss und finden die Kante im Bild, feiner als ein Pixel. Der Umriss wird verschoben und gedreht, bis er darauf liegt. Auch Öffnungen zählen und zeigen, wohin das Teil zeigt. Das Ergebnis ist X, Y und der Winkel für den Roboter.",
    "Nothing lies on an even surface. Is the part as bright as what it lies on? Then another color, or the step “More Contrast”, helps.":
        "Auf einer gleichmäßigen Fläche liegt nichts. Ist das Teil so hell wie das, worauf es liegt? Dann hilft eine andere Farbe oder der Schritt „Mehr Kontrast“.",
    "No surface is as large as the part. The nearest has {} % of its area.":
        "Keine Fläche ist so groß wie das Teil. Die nächste hat {} % davon.",
    "Too few edges were found along the outline. Lower the difference an edge needs, or give the part another color.":
        "Am Umriss wurden zu wenige Kanten gefunden. Verringere den nötigen Unterschied oder gib dem Teil eine andere Farbe.",
    "Only {} % of the outline fits what is in the picture.":
        "Nur {} % des Umrisses passen zum Bild.",
    "From above, the part looks the same after a turn. The camera cannot tell which way it points.":
        "Von oben sieht das Teil nach einer Drehung gleich aus. Die Kamera kann nicht erkennen, wohin es zeigt.",
    "With these points, no place can be found.":
        "Mit diesen Punkten lässt sich keine Lage bestimmen.",
    "Lines along the outline": "Linien am Umriss",
    "So much of the outline must fit": "So viel vom Umriss muss passen",
    "The form covers {} % of the surface. {} ways to lie are left to look at.":
        "Die Form deckt {} % der Fläche. {} mögliche Lagen werden noch genauer angesehen.",
    "X {} mm, Y {} mm, turned by {}°. {} % of the outline fits.":
        "X {} mm, Y {} mm, gedreht um {}°. {} % des Umrisses passen.",
    "Room between the fingers": "Abstand der Finger",
    "Library":
        "Bibliothek",
    "{} goes on":
        "{} taktet weiter",
    "The robot does not know where to take the photo. Move it to where its camera sees the part, and take that place over in the step.":
        "Der Roboter weiß nicht, wo er das Foto machen soll. Fahre ihn dorthin, wo seine Kamera das Teil sieht, und übernimm die Stelle in den Schritt.",
    "{} cannot go on: a place is still empty, or still full, and nobody is at work there.":
        "{} kann nicht weiter: Ein Platz ist noch leer oder noch voll, und niemand arbeitet dort.",
    "There is no free place on {} any more. Somebody must take the parts off.":
        "Auf {} ist kein Platz mehr frei. Jemand muss die Teile entnehmen.",
    "Nothing comes to this stop of {}.":
        "An diesen Stopp von {} kommt nichts.",
    "A camera takes a picture, and the image processing finds out where the thing lies. If the robot is in the picture of a fixed camera, it moves aside first. The camera on the robot goes to where it sees the thing.":
        "Eine Kamera macht ein Bild, und die Bildverarbeitung findet heraus, wo das Teil liegt. Steht der Roboter im Bild einer festen Kamera, fährt er vorher zur Seite. Die Kamera am Roboter fährt dorthin, wo sie das Teil sieht.",
    "Camera on the robot":
        "Kamera am Roboter",
    "Choose a table.":
        "Wähle einen Tisch.",
    "No robot puts anything on this table yet.":
        "Noch legt kein Roboter etwas auf diesen Tisch.",
    "{}, stop {}":
        "{}, Stopp {}",
    "{} and {}":
        "{} und {}",
    "The table has only {} stops.":
        "Der Tisch hat nur {} Stopps.",
    "Take from {}, stop {}":
        "Von {} nehmen, Stopp {}",
    "Put on {}, stop {}":
        "Auf {} legen, Stopp {}",
    "With this feed, parts from stop {} never come to stop {}.":
        "Mit diesem Vorschub kommen Teile von Stopp {} nie zu Stopp {}.",
    "There is no camera on the robot yet. “Camera” in the command bar puts one there.":
        "Am Roboter ist noch keine Kamera. „Kamera“ in der Befehlsleiste setzt eine an.",
    "The library: belts, tables, light barriers, cameras and things, each where it suits the rest":
        "Die Bibliothek: Bänder, Tische, Lichtschranken, Kameras und Teile, jedes dort, wo es zum Rest passt",
    "step {}: {}":
        "Schritt {}: {}",
    "Turned Part":
        "Drehteil",
    "Indexing Table":
        "Rundtakttisch",
    "Diameter of the flange":
        "Durchmesser des Flansches",
    "Height of the flange":
        "Höhe des Flansches",
    "Diameter of the hub":
        "Durchmesser der Nabe",
    "Diameter of the bore":
        "Durchmesser der Bohrung",
    "Number of stops":
        "Anzahl der Stopps",
    "Feed for each step":
        "Vorschub je Takt",
    "Time for each step":
        "Zeit je Takt",
    "Height of the plate":
        "Höhe des Tellers",
    "Diameter of a place":
        "Durchmesser eines Platzes",
    "Height of the places":
        "Höhe der Plätze",
    "With its feed it would stop between two places.":
        "Mit seinem Vorschub bliebe er zwischen zwei Plätzen stehen.",
    "It is not level.":
        "Er steht nicht waagerecht.",
    "Take the Photo From Here":
        "Foto von hier aus machen",
    "Where":
        "Wo",
    "Find the Place Automatically":
        "Stelle automatisch finden",
    "Belts, indexing tables, light barriers, cameras and parts to put around a robot":
        "Bänder, Rundtakttische, Lichtschranken, Kameras und Teile rund um einen Roboter",
    "Conveying":
        "Fördern",
    "Sensors and cameras":
        "Sensoren und Kameras",
    "Search":
        "Suchen",
    "Brings parts or takes them away":
        "Bringt Teile oder fährt sie weg",
    "Carries parts from station to station, in steps":
        "Bringt Teile im Takt von Station zu Station",
    "Stops a belt as soon as something comes":
        "Hält ein Band an, sobald etwas kommt",
    "Looks down on a belt and finds the parts":
        "Blickt auf ein Band und findet die Teile",
    "A flange with a hub, as from a lathe":
        "Ein Flansch mit Nabe, wie von der Drehmaschine",
    "A plate or tray that carries parts":
        "Eine Platte oder Ablage, die Teile trägt",
    "A click puts it where it suits the robot and what is there already. Sizes and place can be changed before and afterwards.":
        "Ein Klick setzt es dorthin, wo es zum Roboter und zu allem passt, was schon da ist. Maße und Platz lassen sich vorher und nachher ändern.",
    "The table from above, with what happens at each stop":
        "Der Tisch von oben, mit dem, was an jedem Stopp passiert",
    "{} goes on every {}.":
        "{} taktet alle {}.",
    "Ø {} mm, {} stops, {}° with each step":
        "Ø {} mm, {} Stopps, {}° je Takt",
    "stop {}: {}":
        "Stopp {}: {}",
    "Load":
        "Beladen",
    "Unload":
        "Entladen",
    "SCARA for loading":
        "SCARA zum Beladen",
    "SCARA for unloading":
        "SCARA zum Entladen",
    "Stops":
        "Stopps",
    "Turns clockwise":
        "Dreht im Uhrzeigersinn",
    "Also a belt with parts and a tray, ready to run":
        "Band mit Teilen und Ablage gleich mit anlegen",
    "For robots that are made here: parts come on a belt, the camera on the robot finds them, and in the end they lie on a tray":
        "Für Roboter, die hier neu entstehen: Teile kommen auf einem Band, die Kamera am Roboter findet sie, und am Ende liegen sie auf einer Ablage",
    "Propose":
        "Vorschlag",
    "Load and unload, one robot for each":
        "Beladen und Entladen, je ein Roboter",
    "Tray":
        "Ablage",
    "Nobody puts parts on the table yet.":
        "Noch legt niemand Teile auf den Tisch.",
    "Nobody takes parts off the table yet.":
        "Noch nimmt niemand Teile vom Tisch.",
    "One part with each step.":
        "Ein Teil je Takt.",
    "More sizes":
        "Weitere Maße",
    "Click on a stop and choose what happens there.":
        "Klicke auf einen Stopp und wähle, was dort passiert.",
    "{} parts with each step: every robot works at {} stops.":
        "{} Teile je Takt: Jeder Roboter arbeitet an {} Stopps.",
    "new SCARA":
        "neuer SCARA",
    "Parts from stop {} never come to a stop where they are taken off.":
        "Teile von Stopp {} kommen nie an einen Stopp, an dem sie entnommen werden.",
    "{}: stop {}":
        "{}: Stopp {}",
    "{}° – one place further":
        "{}° – einen Platz weiter",
    "{}° – {} places further":
        "{}° – {} Plätze weiter",
}


def strings():
    found = []
    for path in sorted(SOURCE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) in ("N", "tr")
                    and node.args and isinstance(node.args[0], ast.Constant)):
                if node.args[0].value not in found:
                    found.append(node.args[0].value)
    return found


used = strings()
missing, stale = [s for s in used if s not in DE], [s for s in DE if s not in used]
if missing or stale:
    sys.exit(f"missing: {missing}\nstale: {stale}")
rows = "".join(
    f"<message><source>{escape(s)}</source><translation>{escape(DE[s])}</translation></message>\n"
    for s in used)
ts = TARGET / "FeatureFlow_de.ts"
ts.write_text('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>\n'
              '<TS version="2.1" language="de_DE" sourcelanguage="en_US">\n'
              f"<context><name>FeatureFlow</name>\n{rows}</context>\n</TS>\n")
subprocess.run([sys.argv[1], str(ts)], check=True)
