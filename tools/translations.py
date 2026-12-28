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
    "Show fitting relations and mates beside the pointer":
        "Passende Beziehungen und Verknüpfungen neben der Maus anzeigen",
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
    "Solve Mates": "Verknüpfungen lösen", "Drawing": "Zeichnung", "New Drawing": "Neue Zeichnung",
    "Model View": "Modellansicht", "Projected Views": "Projizierte Ansichten",
    "Detail View": "Detailansicht", "Break View": "Bruchkantenansicht", "Note": "Bezugshinweis",
    "Balloon": "Stücklistensymbol", "Surface Finish": "Oberflächenangabe",
    "Weld Symbol": "Schweißsymbol", "Hatch": "Schraffur", "Centerline": "Mittellinie",
    "Export DXF": "DXF exportieren", "Front": "Vorderseite", "Back": "Rückseite", "Left": "Links",
    "Right": "Rechts", "Top": "Oben", "Bottom": "Unten", "Isometric": "Isometrisch",
    "Normal To": "Normal auf", "Zoom to Fit": "In Fenster zoomen",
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
    "SolidWorks keys (S, F, Space, Ctrl+1 to Ctrl+8, Ctrl+B)":
        "SolidWorks-Tasten (S, F, Leertaste, Strg/Cmd+1 bis 8, Strg/Cmd+B)",
    "SolidWorks mouse navigation (needs a middle mouse button)":
        "SolidWorks-Mausnavigation (braucht eine mittlere Maustaste)",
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
