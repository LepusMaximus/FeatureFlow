# FeatureFlow

**FreeCAD for hands that know other workflows. The way to go is FeatureFlow.** A workbench for people coming from
other CAD programs: it arranges FreeCAD's own commands the way you are used to and adds
the sketch-and-feature order. Your files stay normal FreeCAD files and open without the addon.

![FreeCAD 1.1](https://img.shields.io/badge/FreeCAD-1.1-blue) ![License](https://img.shields.io/badge/license-LGPL--2.1--or--later-green)

https://github.com/user-attachments/assets/26332044-8e34-4790-b82e-b82bbdd16fca

![Editing an extruded boss with the dark theme](docs/feature-dark.png)

> **Early version.** The addon is tested automatically on macOS with FreeCAD 1.1.
> Windows and Linux have not been tested yet. Please report what does not work.

## Install

You need [FreeCAD 1.1](https://www.freecad.org/downloads.php) or later.

**With the Addon Manager (the same on Mac, Windows and Linux)**

1. In FreeCAD, open *Preferences > Addon Manager* and add this custom repository:
   `https://github.com/LepusMaximus/FeatureFlow`, branch `main`.
2. Open *Tools > Addon Manager*, find *FeatureFlow* and install it.
3. Restart FreeCAD and choose *FeatureFlow* in the workbench selector.

**By hand**

1. [Download the ZIP](https://github.com/LepusMaximus/FeatureFlow/archive/refs/heads/main.zip) and
   unpack it.
2. Rename the folder that contains `package.xml` from `FeatureFlow-main` to `FeatureFlow`.
3. Open FreeCAD's `Mod` folder. Create it if it is missing.

   | System | Folder | How to open it |
   | --- | --- | --- |
   | Mac | `~/Library/Application Support/FreeCAD/v1-1/Mod` | Finder: *Go > Go to Folder*, paste the path |
   | Windows | `%APPDATA%\FreeCAD\v1-1\Mod` | Press `Win+R`, paste the path |
   | Linux | `~/.local/share/FreeCAD/v1-1/Mod` | File manager: press `Ctrl+L`, paste the path |

4. Move the `FeatureFlow` folder into it, restart FreeCAD and choose *FeatureFlow* in the
   workbench selector.

If there is no `v1-1` folder, or if FreeCAD came as a Flatpak or Snap, your folder is a different one.
Enter `App.getUserAppDataDir()` in FreeCAD's Python console (*View > Panels > Python console*) to
see where it is, and use `Mod` in there.

**Start and look**

To start with FeatureFlow every time: *Preferences > Workbenches > Start up workbench*.
For the matching look, choose *FeatureFlow Dark* or *FeatureFlow Light* under
*Preferences > General > Theme* and restart FreeCAD once more.

## First part in one minute

1. Create a new document, pick a plane and choose **Sketch**.
2. Draw a rectangle. Click a line to get its relations, or use **Smart Dimension**.
3. Choose **Extruded Boss**. The sketch closes and is extruded.
4. Set the length and confirm with the green check mark at the top right of the 3D view.
5. Pick a face of the part and choose **Sketch** again for the next feature.

## What it does

- **Command bar** with the tabs Features, Sketch, Surfaces, Evaluate, Sheet Metal,
  Assembly, Drawing, Simulation, Robot and 3D Print. The tab follows what you do. Tooltips show FreeCAD's own command name.
- **Sketch and feature order.** Pick a plane or face and choose *Sketch*. Choose
  *Extruded Boss* inside a sketch and the sketch closes and is extruded. Choose it
  with no sketch and one is started first. A body is created when there is none.
- **Keys:** `S` shortcut bar at the pointer, `Space` view orientation, `F` zoom to
  fit (also a button at the top right, for parts and drawings), `Ctrl+1` to `Ctrl+7` standard views, `Ctrl+8` normal to, `Ctrl+B` rebuild.
  On a Mac, use `Cmd` for `Ctrl`.
- **Sketch relations:** select entities in a sketch and a small bar beside the
  pointer offers only the relations that fit, with familiar names, including
  Collinear, Concentric, Coradial and Midpoint. It lists the existing relations to
  delete, and refuses one that would over-define the sketch.
- **Mates:** select faces, edges or points of two parts (hold `Ctrl` or `Cmd`) for
  Coincident, Concentric, Tangent, Parallel, Perpendicular, Lock, Distance and
  Angle. The first part is fixed automatically, parts move the shortest way,
  contradicting mates are refused, and the alignment can be flipped. Reference planes
  of parts and of the assembly work like faces.
- **Advanced mates:** Width (two parallel faces on each part), Symmetric (a plane and
  one entity on each of two parts) and Path (a point and connected edges).
- **Smart Dimension:** FreeCAD's dimension tool, but circles and arcs are measured from
  their centers (hold `Shift` for the edges), the value is entered beside the pointer,
  and a dimension that would over-define the sketch becomes a driven one.
- **Drawing from Model:** one click makes a sheet with front, top, side and isometric view of
  the part or assembly, at a fitting scale and with the title filled in. Line widths, line
  types, arrows and lettering follow DIN EN ISO 128 and 3098. For an older drawing, choose
  *Apply DIN EN ISO* from the menu of the same button.
- **Dimensions on a drawing:** select an edge, a circle, two holes and so on, and the bar
  beside the pointer offers the dimensions that fit. *Model Dimensions* brings those of your
  sketches and features onto the sheet. When the part changes, they find their edges again.
  One whose edge is gone turns red.
- **Ordinate Dimensions:** click an edge or a zero point, then everything to measure from it,
  until `Esc`. Numbers that would touch move apart, with a jog in their line. Drag a number,
  or right-click it, for a jog of your own. *Dimensions from an Edge*, in the menu of the same
  button, does it with parallel dimensions. Each one is independent afterwards.
- **Tidy dimensions:** the first one stands 10 mm from the outline and each further one 7 mm,
  short ones inside. Those you move stay where you put them; *Arrange Dimensions* lines all of
  them up again. Right-click a dimension, or use *Interrupt Lines*, to break its lines
  where they cross other dimensions.
- **Center Lines:** center marks and center lines for all holes and round parts at once. They
  follow the model, and a second click removes them.
- **Parts List:** the list and a numbered balloon for each part of an assembly, together.
- **Sheet Metal:** base flange, edge flange, hem, sketched bend, cutout, corner relief and more, the
  flat pattern with one click, and a DXF for cutting. See below.
- **Simulation:** choose a material, click the faces that are held and those that carry a force
  or pressure, and press *Calculate*. Mesh and calculation run by themselves, and stress,
  deflection and safety factor appear in color on the part. Also for assemblies, natural
  frequencies, buckling, shocks and vibration, large deformations, contact, permanent bending, heat,
  moving mechanisms and a wind tunnel. The mesh shows its quality and refines itself. See below.
- **FEM:** all tools of FreeCAD's own FEM workbench in one tab, in the same style: every load and
  support, beams and shells, electric and flow studies, all solvers, filters and diagrams.
- **Print Check:** finds what a filament printer cannot make well, leads you from spot to spot, says
  what to change, and changes it with one click where the way is clear. See below.
- **Optimize Shape:** takes away the material that carries little and shows how strong the
  lighter part is.
- **Themes:** *FeatureFlow Dark* and *FeatureFlow Light* for all of FreeCAD, chosen under
  Preferences > General > Theme. Under-defined sketches are blue, defined ones black
  (white in the dark theme).
- **Modern icons:** drawn anew for the tools above, always used in FeatureFlow's own bars.
  With a FeatureFlow theme, all of FreeCAD uses them after a restart, and its remaining
  icons get matching flat colors. Can be turned off in the options.
- **Fillets keep their edges:** in files made with FeatureFlow, a fillet or chamfer stays on its
  edge when a dimension of the sketch changes. Plain FreeCAD 1.1 often loses it with *Invalid edge
  link*. For older files: *FeatureFlow > Keep References*. Can be turned off in the options.
- **One tidy window:** FreeCAD's toolbars that the command bar replaces are out of the way,
  also while editing. Tasks open on the left at full height, beside the model tree. Both can
  be turned off in the options, and everything returns to its place when you leave FeatureFlow.
  New, open, save, undo, redo and the choice of the workbench (*FeatureFlow* ▾, for
  example to FreeCAD's own FEM) sit at the left of the command
  bar. The arrows beside them show recent files and the steps you can undo. Small toolbars of
  other addons, with up to three buttons, move into the bar too.
- **Claude builds with you:** connect the Claude app and write what you need, see below.
- **Confirmation corner** at the top right of the 3D view: exit the sketch or discard
  its changes, accept or cancel a feature or joint.
- **Mouse:** rotate with the middle mouse button, with `Ctrl` to move and `Shift` to
  zoom. Off by default because it needs a middle mouse button. Turn it on with the tool
  icon at the right of the bar.
- English and German.

All of this applies only while FeatureFlow is active, including while FreeCAD
edits a sketch or feature opened from it. Your shortcuts and preferences are not
changed, except by a theme you choose yourself, and in two points for drawings: the first
drawing made with FeatureFlow chooses ISO 128 as FreeCAD's line standard (*Preferences >
TechDraw*, a later choice of yours stays), and an arrow size of 0.16 mm or a missing font, which
FreeCAD 1.1 can store by mistake, is set back to FreeCAD's defaults. If your task panel floats over the 3D view,
its place in FreeCAD's window layout is changed for that time and then put back. The addon makes no network
connections. Only the Claude connection, off until you switch it on, opens a port that other
computers cannot reach.

## Is it strong enough?

![An optimized bracket with its stress in color, and the panel with the steps](docs/simulation.png)

The *Simulation* tab leads through the steps in a panel at the right. A tick marks what is done.

1. Click the part and choose **New Study**, then a **material**. The list has typical values
   of common steels, aluminum, titanium and plastics, and you can enter your own.
2. Click a face. The bar beside the pointer offers **Fix**, **Force** and **Pressure**. Set the
   value and direction of a force in the panel.
3. Press **Calculate**. A simple part takes a few seconds, and you can go on working.
4. The panel says whether the part holds and how much reserve it has. Switch between safety
   factor, stress and deflection, or let the deformation move.

![A shaft cut open, with the mesh, the stress inside and the forces of its support](docs/fem-section.png)

**Look closer:** *More …* shows principal and shear stresses, single directions, contact pressure and
the error of the mesh. *Section* cuts the part open, *Value* reads the number at a place, and
*Report* writes a page with all inputs, results, forces of the supports and a picture.

**Supports and loads**, in the menus of *Fix*, *Force* and *Heat*:

| Held | Loaded | Heat |
|---|---|---|
| Fixed | Force, pressure | Temperature |
| Sliding support, also for symmetry | Torque | Heating power at a face |
| Bearing: outward, along, turning | Bearing load on half a bore | Heat made inside the part |
| Elastic support | Remote force with moment | Cooling by air or a liquid |
| Given movement | Weight, rotation | Radiation |

**Mesh:** *Check mesh* makes the mesh alone, colors each element by its quality and tells its size,
aspect ratio and smallest angle. Behind ⚙ you set the edge length, the elements per circle and
finer places, or let the mesh refine itself until the result is steady. Each result names its
estimated error.

![The mesh of a shaft, colored by quality, with a bar chart of its elements](docs/fem-mesh.png)

**Other studies**, chosen at the top of the panel:

- **Frequency:** the six lowest natural frequencies, with the shape of each vibration.
- **Buckling:** at how many times the load a thin part gives way to the side, with six shapes.
- **Dynamic:** a load that comes suddenly, rises, hits like a shock or vibrates. A curve shows the
  stress over time. Click it to see the part at that moment.
- **Heat:** temperatures, heating power, radiation, and cooling by air or a liquid. You get the temperatures
  and, if a face is fixed, the stresses from them, in the end or while the part warms up.
- **Motion:** an assembly moves as its mates allow, with real masses. Add motors with a speed or a
  torque, springs, dampers, forces and gravity. The movement plays in the model, and curves show the
  torque and power a motor needs, the force in each mate, and position and speed.
  Parts collide, slide with friction, bounce and stack. Loose parts without mates work, too.
- **Wind Tunnel:** air, water or oil flows around the part or through it. Moving streaks, a plane with
  its eddies and the pressure on the surface show how. You get the force and the drag coefficient, or the
  pressure lost in a pipe. For a flow through a part, click the flat face around each opening,
  such as the ring at the end of a pipe.
- **Large deformations:** a switch for thin and soft parts that bend a lot. The load is then
  followed step by step.

- **How parts touch:** for all parts of an assembly or for each pair: firmly joined, sliding, with
  friction, without friction, gripping, or not connected. Small gaps can be bridged, and a press fit
  pushes the faces apart.
- **Permanent bending:** beyond the yield strength the material yields and gets stronger. The load is
  put on and taken away again, and you see what stays bent and how far the material is stretched.

![A crank drive that a motor turns, colored by speed, with the torque of the motor](docs/motion.png)

![Air flows past a car, with the speed in color and the eddies behind it](docs/wind-tunnel.png)

**Assemblies:** choose the assembly instead of a part. Each component can have its own material.


**A lighter shape:** set how much material may stay and press **Optimize Shape**. Held and loaded
faces stay, and *Keep Material* protects others. The smoothed result is calculated again as a part
of its own, so you see its real reserve. This takes half a minute to a few minutes. Take the shape
over as a solid body, or save it as STL for 3D printing.

**What to know**

- At first all parts of an assembly are firmly joined where they touch, as if glued. Screws
  have no preload, and parts that do not touch are not connected. Mates do not count.
- Parts that lift off and rub are for the strength study. Frequency, buckling and the quick dynamic
  study treat such pairs as sliding or joined. A part that nothing but contact holds has to be pressed on. Several loose
  layers can take minutes.
- Without *Permanent bending* the material springs back completely: beyond the yield strength the
  numbers are too high to be true. With it, tensile strength and stretch are usual values for the
  material, a part does not tear, and materials of your own yield without getting stronger.
- No fatigue. *Buckling* is for a perfectly straight part; real ones give way earlier, so keep a
  reserve of 3 or more.
- Beams and shells, electric and flow studies are in the *FEM* tab. There FreeCAD's own windows
  open. The solvers Elmer, Mystran and Z88 have to be installed separately, and FeatureFlow says so when
  one is missing. Electric, magnetic and flow studies need Elmer. On a Mac with Homebrew:
  `brew install elmercsc/elmerfem/elmer`. FeatureFlow then finds it by itself.
- *Dynamic* adds up the lowest natural vibrations, which suits small deformations. Together with
  *Large deformations* it follows each step without damping, and that can take many minutes.
- *Heat* lets faces radiate to their surroundings, not to each other, and material values do not change with temperature.
- In *Motion* the parts are rigid. Limits of mates act as end stops. Mates have no play and no
  friction of their own; use a damper. When several mates hold the same direction, how they share
  the force is an assumption.
- *Collisions* leave out parts with a mate between them, since a shaft fills its hole, and parts that
  overlap from the start; the panel names the latter. Friction and bounce are the same for all parts.
  The force of an impact is averaged over a few milliseconds, because a rigid part has no real peak.
  Clearances below about 0.1 mm are too small to be certain. Many parts that lie on each other can
  take minutes.
- *Wind Tunnel* is for comparing shapes and for a good estimate. In our checks, the drag of a cube, a
  plate and a cylinder, and the pressure loss of straight pipes, came within about 25 % of the
  values in books; that of a ball was up to 30 % too low. Slender shapes whose drag is mostly friction, such as wings, are less
  certain, and so is where the flow leaves a round body. Walls are smooth, the density is constant
  (air up to about 100 m/s), and there is no ground, no free water surface and no heat. The part
  stands still. In a pipe, the streaks show the mean flow.
- A lighter shape is only offered for a single part with a constant load.
- Material values are typical ones. Use those of your supplier when it matters. Printed plastic is
  often much weaker between its layers.
- Directly at the edge of a held face and in sharp inner corners the stress rises the finer the
  mesh is. The panel says so when the peak is at such an edge.
- The optimized shape is the stiffest for exactly these loads and this weight. It knows nothing
  about other loads, or about how the part is made.
- It does not replace the check by an engineer where people or property depend on the part.

It uses the mesher Gmsh and the solver CalculiX, which come with FreeCAD's downloads. The study is a
normal FreeCAD FEM analysis. *Open in FEM* hands it to the *FEM* workbench with FreeCAD's own mesh and
solver, and names what is different there. `tests/solver_test.py` compares about 45 results with
formulas from books. The optimization, the motion and the wind
tunnel are FeatureFlow's own; VTK, which comes with FreeCAD as well, finds where parts touch.
Everything is calculated on your computer.

## Can it be printed?

![A bridge that is too long, marked on the part, with the chamfer that repairs it](docs/print-check.png)

For printers that lay down filament (FDM). Choose *Print Check* in the *3D Print* or *Evaluate* tab.

1. Set the material, the nozzle and the layer height once. They stay for all parts.
2. **Print Check** colors what is a problem: red will fail, amber may turn out poorly. The blue plate is
   the bed of the printer.
3. If the part prints better lying differently, the panel says so and lays it down with one click. Or
   choose a flat face that goes on the bed. The part itself does not move in the model.
4. **Next Spot** flies to each spot, says what is wrong and what to change, such as "Wall only 0.6 mm
   thick. Make it 1.2 mm".
5. Where the way is clear, a button does it, and *Undo* takes it back: a 45° chamfer below an overhang or at
   the ends of a bridge, a chamfer instead of a rounded bottom edge, or the right number for a wall, a
   floor, a gap, a hole, a pin or a shaft that is too tight. *Fine as it is* leaves a spot out.
6. **Save for Slicer** writes a 3MF or STL, lying as it should be printed.

It looks for overhangs, long bridges, thin walls and floors, gaps that fuse, small holes and pins, shafts
with too little play in holes of the other parts, and parts that tip over or stand on a small area.
When the model changes, it checks again.

**What to know**

- The limits are usual rules of thumb for a well adjusted printer: for PLA with a 0.4 mm nozzle an
  overhang of 50° from the vertical, a bridge of 15 mm, walls of two lines, holes of 2 mm and a play of
  0.3 mm. Other materials have lower ones. Your printer may do better or worse.
- After a repair the part is checked again. If the spot is still there, or something else would fail,
  the change is taken back and you are told. A chamfer also changes the shape for what is mounted
  below it, so have a look at it.
- Chamfers need a part made of features. An imported part is checked as well, but not repaired.
- Lengths of overhangs and bridges are measured on a grid, to within about 1 % of the part's size.
- It does not know the loads: a part is weaker between its layers. It does not look at warping, print
  time, the size of your printer or modeled threads.

## Sheet metal

The tab *Sheet Metal* puts the free addon
[SheetMetal](https://github.com/shaise/FreeCAD_SheetMetal) by Shai Seger and others into the order of
clicks you are used to. Install it with the Addon Manager (search for *SheetMetal*) and restart
FreeCAD. Until then, the tab only offers to do that.

1. Draw an outline and choose **Base Flange**. An open line becomes a bent profile.
2. Choose **Edge Flange** or **Hem** and click an edge. A tool tells you what to click if nothing
   fitting is selected. *Tab*, *Sketched Bend* and *Cutout* take a sketch on the sheet.
   *Convert to Sheet Metal* starts from a solid body, *Corner Relief* cuts the corners free.
3. **Flat Pattern** shows the part unfolded with its bend lines and the size of the blank. Another
   click folds it again. It always follows the part. *K-Factor and Bend Lines*, in the menu of the
   same button, sets the K-factor or a material table.
4. **Save DXF** writes the blank for cutting, with the layers `OUTLINE`, `CUTOUT`, `BEND` and
   `BEND_TEXT`.

![A bracket unfolded, with bend lines, bend angles and the size of the blank](docs/sheet-metal.png)

The K-factor starts at 0.4. For parts that have to fit, ask your workshop for the right value. A part
only unfolds if it has the same thickness everywhere and an open seam where walls meet.

## Build with Claude

![A plate that Claude built through the connection](docs/claude.png)

| System | Claude app | Connection |
| --- | --- | --- |
| Mac | macOS 13 or later | Tested up to the Claude app itself |
| Windows | Windows 10 or later | Should work, not tested yet |
| Linux | Beta, for Ubuntu 22.04 or Debian 12 and later | Should work, not tested yet. Needs `python3` if FreeCAD is an AppImage, Flatpak or Snap |

The rest of FeatureFlow does not need the Claude app.

Write "make a plate 80 x 50 with two holes" in the [Claude app](https://claude.com/download) and
watch it appear in your open FreeCAD, as normal sketches, features and mates that you can edit.
You use your own Claude account, no API key is needed.

1. Click **Claude** at the right of the command bar and agree to the connection.
2. The first time, the Claude app opens and asks to install the FeatureFlow extension.
3. Start a new chat and say what to build. The Claude app asks before it uses a tool, unless you
   allow it there for good.

Claude can read the model, measure it, look at the 3D view, draw sketches with relations and
dimensions, extrude, cut, revolve, round, chamfer, shell, pattern and mirror, change values,
create assemblies and add mates. It cannot save or open files.

**What to know**

- The connection is off until you click the button. It ends when you click it again, leave
  FeatureFlow or close FreeCAD.
- What Claude looks at (names, sizes, pictures of the model) goes to Anthropic as part of your chat.
- Each change is one undo step. While you edit something yourself, Claude has to wait.
- The port is open to this computer only, and each request needs a secret that only your user
  account can read.
- Python code is off. You can allow it in the menu of the button until FreeCAD closes. It can then do
  what any program of yours can, so read the code before you approve it.
- Claude makes mistakes. Check measurements before you make a part.

### In pictures

| Sketch relations | Mates |
| --- | --- |
| ![Bar with the relations that fit two lines](docs/relations.png) | ![Bar with the mates that fit two faces](docs/mates.png) |

![Editing a sketch with the light theme](docs/sketch-light.png)

![Drawing with dimensions from the model and center lines](docs/drawing.png)

## Robots

![An arm with six axes that carries a part, with its way, points and program](docs/robot.png)

The *Robot* tab works like a teach pendant.

1. Choose a **SCARA** or an arm with **5** or **6 axes**. *Set Up* changes its sizes, the limits and
   speeds of its axes and the tool (TCP).
2. Move it by hand: each axis by itself, or the tool along X, Y and Z and about A, B and C, as seen
   by the robot, the world or the tool. One click is one step; hold the button to keep moving, or
   type a number. Or take a link of the arm in the 3D view and pull: its axis turns or slides, and
   the others stay. A ring shows how far it can go; the bar above keeps the place as PTP, LIN or
   CIRC. Shift goes in fine steps, Esc puts the axis back. *By Mouse* turns this off.
3. Keep where it stands with **PTP**, **LIN** or **CIRC**. For an arc, click once on the way and again
   at the end. Set speed and rounding of each point, and add waiting and the gripper.
4. **Run** the program. A curve shows the speed of the tool; click it to see that moment. Points
   that cannot be reached that way are red, and the panel says why.

![An axis taken with the mouse, its ring and the bar that keeps the place](docs/robot-axes.png)

![The gripper and a post, both red where they hit each other](docs/robot-collision.png)

**Collisions:** the panel tells at which point and time the arm, or the part in its gripper, hits
something, and what. That stretch is red on the way and on the curve, and at such a moment the parts
that hit each other are red, too. You are also warned when you move the robot by hand. All visible
parts around the robot count; hide what should not. *Collisions* turns this off.

When the gripper closes, it carries the part that is at the tool. In the model the part stays in its
place.

![A camera beside the gripper, its lines of sight and its picture](docs/robot-camera.png)

**Camera:** *Put a Camera on the Robot* sets one beside the gripper. Its picture appears over the 3D
view and follows the robot; the violet lines in the model end at the working distance. *Set Up* changes
its place on the flange, its angle of view and its pixels. The step **Photo** stops the robot and
takes a picture. *Save All Photos* writes them as PNG files, together with `photos.json`: for each
photo the time, the axes, where the camera and the robot's foot were (4 × 4 matrices in mm) and the
camera matrix, as image processing needs them.

**Belts, tables and cameras:** put together how robots work with belts and indexing tables, without
programming. All parts are in the *Library* of the tab *Robot*. A click puts one where the robot reaches
it, and it can be moved and resized.

![A SCARA stacks parts from one belt on carriers on another](docs/robot-cell.png)

To stack two parts on each carrier, for example:

1. *New Robot*, *SCARA*.
2. *Library*: *Conveyor Belt*, *Workpiece*, *Light Barrier*, *Camera on a Stand*: the belt that brings
   the parts. Confirm each with OK.
3. *Conveyor Belt*, *Carrier*, *Light Barrier*, *Camera on a Stand*: the belt with the carriers.
4. In the card *Sequence* choose *+ Add Step*, one after the other: *Run a Belt* (choose belt 2),
   *Repeat* (2 times: so many parts come on top of each other), *Run a Belt* (belt 1), *Photo*, *Pick*,
   *Photo*, *Place*. Each step proposes the belt or camera that suits those before it.
5. *Run Sequence*. The number beside it says how often all steps run, each time with a new carrier.

Any other order works, too. There are these steps:

- **Run a Belt** until a light barrier is interrupted, or for a way. The next step begins at once;
  photos, picking and placing wait by themselves until the belt stands.
- **Photo** with a fixed camera, out of whose picture the robot moves by itself, or with the camera on
  the robot. That one finds by itself where to take the photo; *Take the Photo From Here* keeps a place of
  your own.
- **Pick** and **Place** where a camera has seen something, at a stop of an indexing table, or at a fixed
  place. Parts come on top of what lies there already. A pattern such as 2 × 2 fills a pallet, layer by
  layer.
- **Move** to a point that you have taught, **Wait** and **Repeat**.

*On the Belts* says what comes on each belt: a workpiece, a carrier or any part of your model that
lies on it: cut or bent sheet metal, shafts, rings. *…* sets speed, direction and how far things lie
off. What does not fit is said in red, at the part or at the step.

- The robot finds by itself where it can hold a part: on an even surface, with the fingers on both
  sides of a shaft, or by what stands up from it, such as a hub. *Set Up* has the room between the fingers.
- A part comes to lie as its form allows, for example shafts in the V grooves of a tray that you have
  drawn. That they roll away from an even surface is not calculated.

- While a sequence runs, the step at work is bold. The table shows the corrections, how far each part
  lies from where it belongs, and the time it took. Collisions are listed; click one to see it.
- *Write a log after each run* saves three tables beside the document: parts with corrections, speeds
  of the tool, axes and belts every 20 ms, and the signals. *Save Log* writes it elsewhere.
- *Save Video* makes a video of the run, from where you look at the model and at the chosen pace, with
  the pictures of the cameras.

**Indexing table:** *Library*, *Indexing Table* shows the table from above.

![Two SCARAs load and unload an indexing table with eight stops](docs/robot-table.png)

1. Enter the diameter, the number of stops and the feed for each step, such as 45° or 90° with 8 stops.
2. Click on a stop and choose which robot loads or unloads there, or *new SCARA*. *Propose* does it for
   you.
3. OK. With *Also a belt with parts and a tray, ready to run*, new robots get all they need at once.
4. *Run Sequence*.

- With 90° and 8 stops, the table goes two places further with each step, and each robot works at two
  stops.
- The table goes on as soon as all its robots are done. Several robots run together, and collisions are
  looked for between them, too.
- *Set Up* in the card *Indexing Table* opens the same window again; the steps of the robots follow.

**Image processing:** the cameras see only pictures of the 3D view, and a row of steps finds the part
in them. *Image Processing* shows in the picture what each step does. Put the steps together as you
like, without programming: cut, smooth, more contrast, find even surfaces or separate bright and dark,
fill holes, remove spots, choose the surface, feel the edges, lines and corners, and pixels to
millimeters. Parts that are no plain rectangles are found by their outline, which is known from the
model. At the end it says how far the result is from where the part really lies.

![The steps of the image processing and what one of them finds](docs/robot-vision.png)

**Standard parts:** belts, indexing tables, light barriers, cameras on a stand, workpieces, turned parts,
carriers and covers in your sizes. *Change Sizes* changes the selected one and where it stands. They move and give signals only
while a sequence runs.

**Your own robot:** build an assembly whose parts follow one another with mates that turn or slide,
and choose *Use the assembly as a robot*. The limits of hinges and sliders become those of the axes.

**What to know**

- The angles A, B and C turn about Z, the new Y and the new X, in this order.
- The robots have usual proportions but are not those of a maker. Enter the sizes, limits and speeds
  of yours.
- The cycle time is an estimate. Every controller speeds up and rounds corners in its own way.
- Collisions are looked for at most 8 mm apart along the way. Parts may touch. Links next to each
  other, parts of the arm that overlap with all axes at zero, the foot on its table, and the gripper
  with the part that it takes are not looked at. The search does not replace a safety check.
- The camera's picture is drawn like the 3D view: without lens distortion, shadows, noise or blur. Its
  housing does not count as something that can hit other parts.
- There is no output for a maker's controller yet.
- Arms with fewer than six axes cannot turn the tool every way. On a line, five axes keep the place
  and turn the tool as closely as they can.

## Limits

- It does not change the modelling kernel and does not read other CAD programs'
  own part files.
- Dialogs are FreeCAD's own.
- Rarely used sketch tools, such as B-spline tools, are in FreeCAD's *Sketch* menu, and
  *Part*, *Group*, *Link* and *Variable Set* under *FeatureFlow > Structure*. To get all of
  FreeCAD's toolbars back, use the tool icon at the right of the bar.
- Mates are stored as FreeCAD joints: Coincident, Tangent and Distance as *Distance*,
  Concentric as *Cylindrical* or *Ball*, Lock as *Fixed*. Width and Path measure the
  parts; after a size change they follow at the next rebuild (`Ctrl+B`) or when the
  assembly is opened. Path keeps a point at a set percentage and does not follow a drag.
- A few pictures keep FreeCAD's look, such as mouse pointers and some tree icons.
- Mouse gestures (right-drag) are not included.
- The Surfaces tab only regroups FreeCAD's commands.
- *Model Dimensions* knows sketches, pads, pockets, holes and fillets of a part. Dimensions in
  assembly drawings, and in section, detail or rotated views, are FreeCAD's own: they can jump
  to another edge after a change, so check them.
- FreeCAD has no ordinate dimensions or interrupted lines, so FeatureFlow draws these lines
  itself. They are in print and PDF, and in a DXF when you save it with FeatureFlow's button, there
  as plain lines and text. They follow the model while FeatureFlow is active. Ordinate numbers are
  always level. Radii and angles are not interrupted.
- The parts list takes in new or renamed parts when you click it again.
- Results of a simulation are saved in the document and can make it some megabytes larger. The body
  made from an optimized shape has thousands of small faces, so work on it is slower.
- FreeCAD 1.1 can crash when a drawing is closed while a dimension is selected. Save first.

## Problems and ideas

Please open an [issue](https://github.com/LepusMaximus/FeatureFlow/issues) with your FreeCAD
version (*Help > About FreeCAD > Copy to clipboard*), what you did and what happened.
Remove private details, such as file paths, before you post.

## Development

`tests/run.sh` (also with `FEATUREFLOW_TEST=relations`, `mates`, `mates2`, `drawing`, `dims`,
`dimension`, `layout`, `simulation`, `studies`, `motion`, `flow`, `strength`, `fem`, `native`, `examples`, `robot`, `axes`, `cell`, `table`, `table2`, `onrobot`, `print`, `sheet`, `names`, `theme`, `corner` or `claude`) drives a real FreeCAD with a throwaway profile
(macOS paths by default, set `FREECAD` for others). No window opens, but the plain run,
`dimension`, `theme` and `claude` need one: `VISIBLE=1 tests/run.sh`.
FreeCAD's Python runs `tests/solver_test.py`, which checks the calculation alone. `python3 tools/translations.py <lrelease>`
rebuilds the German texts,
`python3 tools/build_theme.py <share/Gui>` the themes.

The icons are drawn in `tools/icon_drawings.py`. `tools/export_icons.py` writes FreeCAD's own
icons to a folder, `python3 tools/build_icons.py <folder>` builds both sets.

## License

LGPL-2.1-or-later, see [LICENSE](LICENSE). Some icons in `freecad/FeatureFlow/resources/modern`
are recolored versions of [FreeCAD](https://github.com/FreeCAD/FreeCAD)'s icons
(LGPL-2.0-or-later), and the themes build on FreeCAD's own themes (LGPL).

FeatureFlow is an independent project. It is not affiliated with or endorsed by Anthropic.
Claude is their trademark.
