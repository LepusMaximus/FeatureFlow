# SPDX-License-Identifier: LGPL-2.1-or-later
"""The card for the indexing tables: what happens at which stop, and how fast a table is."""
import html

from PySide import QtCore, QtGui, QtWidgets

from . import cell, cellparts, cellplan, celltable, simulation, tableplan
from .catalog import tr
from .simpanel import RED, Card, _quiet, _tool


class TableCard(QtCore.QObject):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.card = card = Card("◎", tr("Indexing Table"))
        self.change = _tool(tr("Set Up…"), self.set_up, tr("The table from above, with what happens at "
                                                           "each stop"))
        card.head.addWidget(self.change)
        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        card.body.addWidget(self.text)
        self._build(card.body)
        self.sum = _quiet()
        card.body.addWidget(self.sum)
        card.hide()

    def _build(self, body):
        """More rows below the stops."""

    def _tables(self):
        owner = self.panel.owner()
        return cellplan.standard(owner.Document, "table") if owner else []

    def set_up(self):
        found = self._tables()
        if len(found) == 1:
            return cellparts.resize(found[0])
        menu = QtWidgets.QMenu(self.card)
        for table in found:
            menu.addAction(table.Label).triggered.connect(
                lambda _=False, t=table: cellparts.resize(t))
        menu.popup(QtGui.QCursor.pos())
        return menu

    def _who(self, table, plan, role, stops):
        """Who does it, as HTML."""
        names = dict.fromkeys(plan.roles[k][1] for k in stops)
        return ", ".join(html.escape(table.Document.getObject(n).Label) for n in names if n)

    def refresh(self):
        tables, lines = self._tables(), []
        self.card.setVisible(bool(tables))
        if not tables:
            return
        for table in tables:
            s, number = cellparts.sizes(table), simulation.fixed
            lines.append("<b>{}</b>: {}".format(html.escape(table.Label), tr(
                "Ø {} mm, {} stops, {}° with each step").format(number(s["diameter"], 0), celltable.data(
                    table)["many"], tableplan.degrees(s["feed"]))))
            plan = tableplan.Window.PLAN(s, tableplan.roles_of(table))
            for role, (title, _color) in tableplan.ROLES.items():
                stops = sorted(k for k, r in plan.roles.items() if r[0] == role)
                if stops:
                    who = self._who(table, plan, role, stops)
                    lines.append("· " + tr("stop {}: {}").format(cell.stops_text(stops), tr(title)) + (
                        f" ({who})" if who else ""))
            lines += [f'<span style="color: {RED};">{html.escape(t)}</span>' for t in plan.troubles()]
        self.text.setText("<br>".join(lines))
        run = self.panel.cell.run
        self._fill(run if run is not None and run.record is not None and hasattr(run, "line") else None)

    def _fill(self, run):
        """What a run has shown, or None."""
        self.card.set_done(run is not None)
        self.sum.setVisible(run is not None)
        if run is not None:
            self.sum.setText(self.paces(run))

    @staticmethod
    def paces(run):
        found = ((run.line.steps_of(name), run.owner.Document.getObject(name)) for name in run.line.tables)
        return " ".join(tr("{} goes on every {}.").format(table.Label, simulation.text(
            round(step, 2), "s")) for step, table in found if step)
