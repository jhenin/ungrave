"""A `verovio` module for Pyodide: the calls `ungrave.proof` makes, passed to verovio's JavaScript toolkit
(loaded in the worker as `self.verovio`), so that the proof is made by ungrave's own code."""
import js
from pyodide.ffi import to_js

LOG_OFF, LOG_ERROR, LOG_WARNING, LOG_INFO, LOG_DEBUG = 0, 1, 2, 3, 4


def enableLog(level):
    js.verovio.enableLog(level)


def _js(options):
    return to_js(options, dict_converter=js.Object.fromEntries)


class toolkit:
    def __init__(self):
        self._tk = js.verovio.toolkit.new()

    def setOptions(self, options):
        return self._tk.setOptions(_js(options))

    def loadData(self, data):
        return self._tk.loadData(data)

    def getMEI(self, options=None):
        return self._tk.getMEI(_js(options or {}))

    def getPageCount(self):
        return self._tk.getPageCount()

    def renderToSVG(self, page=1):
        return self._tk.renderToSVG(page)

    def redoLayout(self, options=None):
        return self._tk.redoLayout(_js(options or {}))
