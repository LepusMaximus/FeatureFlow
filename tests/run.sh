#!/bin/sh
# SPDX-License-Identifier: LGPL-2.1-or-later
# Runs the GUI test with a throwaway FreeCAD profile; your own is not touched.
# Usage: tests/run.sh [output folder]
# No window opens. Tests that need the 3D view on the screen: VISIBLE=1 tests/run.sh
here=$(cd "$(dirname "$0")/.." && pwd)
freecad=${FREECAD:-/Applications/FreeCAD.app/Contents/Resources/bin/freecad}
out=${1:-$(mktemp -d)}
profile=$(mktemp -d)
mkdir -p "$out" "$profile/Mod"
ln -s "$here" "$profile/Mod/FeatureFlow"
# The group "sheet" needs the addon SheetMetal and the Python package networkx:
# SHEETMETAL=<its folder> NETWORKX=<folder with the package> tests/run.sh
[ -n "$SHEETMETAL" ] && ln -s "$SHEETMETAL" "$profile/Mod/SheetMetal"
[ -n "$NETWORKX" ] && mkdir -p "$profile/AdditionalPythonPackages" &&
  for v in 10 11 12 13 14; do ln -s "$NETWORKX" "$profile/AdditionalPythonPackages/py3$v"; done
[ -n "$PROFILE_CFG" ] && cp "$PROFILE_CFG" "$profile/user.cfg"
if [ -z "$VISIBLE" ]; then
  # FreeCAD hangs when Qt's warnings about missing windows reach its notification area.
  export QT_QPA_PLATFORM=offscreen QT_LOGGING_RULES="default.warning=false"
fi
FEATUREFLOW_TEST_OUT=$out FREECAD_USER_HOME=$profile PYTHONDONTWRITEBYTECODE=1 \
  "$freecad" "$here/tests/gui_test.py" >"$out/freecad.log" 2>&1 &
pid=$!
(
  i=0
  while [ $i -lt ${LIMIT:-110} ] && ! grep -q "Exception while processing" "$out/freecad.log"; do
    sleep 1; i=$((i + 1))
  done
  kill -9 $pid 2>/dev/null
) &
guard=$!
wait $pid
code=$?
kill $guard 2>/dev/null
cat "$out/result.txt"
exit $code
