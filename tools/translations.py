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
    "Interrupt the extension lines where they cross other dimensions. For the selected "
    "dimensions or for all. Click again to close the lines":
        "Maßhilfslinien unterbrechen, wo sie andere Maße kreuzen. Für die gewählten Maße oder "
        "für alle. Ein zweiter Klick schließt die Linien wieder",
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
