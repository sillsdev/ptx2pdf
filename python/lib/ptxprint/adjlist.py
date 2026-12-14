
from ptxprint.utils import refKey
from collections import UserList
import os, re, bisect
import logging

logger = logging.getLogger(__name__)

class Liststore(list):
    """ structure: 
    """

    def get_value(self, line, col):
        return self[line][col]

    def set_value(self, line, col, val):
        self[line][col] = val

    def insert(self, i, row):
        rl = UserList(row)
        rl.iter = i
        super().insert(i, rl)
        for j, r in enumerate(self[i+1:], i+1):
            r.iter = j
        return rl.iter

    def delrow(self, i):
        del self[i]
        for j, r in enumerate(self[i:], i):
            r.iter = j

    def append(self, row):
        rl = UserList(row)
        rl.iter = len(self)
        super().append(rl)
        return rl.iter
        

adjre = re.compile(r"^(\S{3})([A-Z]?)\s*(\d+[.:]\d+(?:[+-]*\d+)?(?:&\d+)?|\S+)\s+([+-]?\d+)(?:\[(\d+)\])?")
refre = re.compile(r"^(\S{3})([A-Z]?)\s*(\d+[.:]\d+(?:[+-]*\d+)?(?:&\d+)?|[^\s\[]+)(?:\[(\d+)\])?")    # [n] is the paragraph, even after k.word
# &n after the verse: the nth time the verse appears in the text (e.g. in a module), set by \vid|occ
restre = re.compile(r"^\s*(?:(?:mrk=|\\)(\S+)\s*)?(?:(?:expand=)?(\d+))?(.*?)$")


class AdjList:
    def __init__(self, centre, lowdiff, highdiff, diglotorder=[], gtk=None, fname=None, tname=None):
        self.lowdiff = lowdiff
        self.highdiff = highdiff
        self.centre = centre

        # book, c:v, para:int, stretch, mkr, expand:int, params, comment%
        if gtk is None:
            self.liststore = Liststore()
        else:
            self.liststore = gtk.ListStore(str, str, int, str, str, int, str, str)
        self.gtk = gtk
        self.changed = False
        self.adjfile = fname
        self.trigfile = tname
        logger.log(15, f"{self.adjfile} ({self.centre}, +{self.highdiff}, -{self.lowdiff})")
        self.ftime = None
        self.db = []
        self.savedVals = {}     # (bk, c:v, para) -> (stretch, expand) as last read or saved (i.e. printed)

    def copy(self, gtk=None):
        res = self.__class__(self.centre, self.lowdiff, self.highdiff, 
                             gtk=gtk, fname=self.adjfile, tname=self.trigfile)
        for row in self.liststore:
            res.liststore.append(list(row))
        res.db = [d.copy() for d in self.db]
        res.savedVals = dict(self.savedVals)
        return res

    def adjustedCount(self):
        """ How many paragraphs have an adjustment (a line change or a non-default expansion) """
        n = 0
        for r in self.liststore:
            try:
                stretch = int(r[3] or 0)
            except ValueError:
                stretch = 1     # unexpected text: count it rather than risk losing it
            if stretch != 0 or r[5] != self.centre:
                n += 1
        return n

    def clear(self):
        self.liststore.clear()
        self.db = []
        self.savedVals = {}

    def _snapshot(self):
        self.savedVals = {(r[0], r[1], r[2]): (r[3], r[5]) for r in self.liststore}

    def __len__(self):
        return len(self.liststore)

    def find(self, bk, cv, para):
        """ Returns (index, found): the row for this paragraph, or where to insert it (-1 = at the end) """
        key = None
        for i, r in enumerate(self.liststore):
            if r[0] == bk and r[1] == cv and r[2] == para:
                return (i, True)
            if key is None:
                key = self.calckey([bk, cv, para])
            if self.calckey(r) > key:
                return (i, False)
        return (-1, False)

    def resetAllBut(self, keep, expand):
        """ Gives every paragraph not in keep no line change, at the given expansion.
            keep: (book, c.v, para) of each paragraph to leave alone, as setval takes them """
        def key(bk, cv, para):
            return (bk, cv.replace(":", "."), int(para or 1))
        keys = {key(*k) for k in keep}
        for r in self.liststore:
            if key(r[0], r[1], r[2]) not in keys:
                r[3] = "0"
                r[5] = expand

    def sort(self):
        allvals = [[*r] for r in self.liststore]
        alldb = self.db[:]
        self.liststore.clear()
        self.db = []
        for a in sorted(range(len(allvals)), key=lambda x:self.calckey(allvals[x])):
            self.liststore.append(allvals[a])
            self.db.append(alldb[a])

    def setval(self, bk, cv, para, stretch, mkr, expand=None, append=False, force=False, comment="", **kw):
        dstr = " ".join("{}={}".format(k, v) for k, v in kw.items())
        row = [bk, cv, para, stretch, mkr, expand or self.centre, dstr, comment]
        if append:
            self.liststore.append(row)
            self.db.append(kw)
            return
        i, found = self.find(bk, cv, para)
        if not found:
            if i >= 0:
                self.liststore.insert(i, row=row)
                self.db.insert(i, kw)
            else:
                self.liststore.append(row)
                self.db.append(kw)
            return
        old = self.liststore[i]
        for j, v in enumerate(row):
            if force or old[j] != v:
                old[j] = v
        self.db[i] = kw

    def calckey(self, row):
        k = refKey("{0} {1}".format(*row))
        # refKey puts a keyword (k.word) in its extras, k[6]: without it every keyword in a book
        # would be the same paragraph.
        res = k[:3] + (k[5], k[6].strip(), row[2], k[3], k[4])
        return res

    def parseline(self, l, lineno=0):
        c = ""
        if '%' in l:
            c = l[l.find("%")+1:].strip()
            l = l[:l.find("%")]
        m = adjre.match(l)
        val = None
        dbval = {}
        if m:
            try:
                val = [m.group(1)+m.group(2), m.group(3), int(m.group(5) or 1),
                                m.group(4), None, self.centre, "", c]
            except ValueError:
                val = None
            dbval = {}
            if val is not None:
                bits = re.split(r"\s*(\S+\s*=\s*\S+)\s*", c)
                if bits is not None and len(bits):
                    rest = " ".join(bits[0::2])
                    val[7] = rest
                    for b in bits[1::2]:
                        (k, v) = (s.strip() for s in b.split("="))
                        if k == "expand":
                            val[5] = int(v)
                        elif k == "mrk":
                            val[4] = v
                        else:
                            if k == "base":     # the earlier name for orig
                                k = "orig"
                            dbval[k] = v
                    val[6] = " ".join(f"{k}={v}" for k, v in dbval.items())
            logger.log(7, f"{lineno}: {val}, {dbval}")
        return val, dbval

    def readAdjlist(self, fname):
        self.adjfile = fname
        allvals = []
        dbvals = []
        self.liststore.clear()
        self.db = []
        with open(fname, "r", encoding="utf-8") as inf:
            for i,l in enumerate(inf.readlines()):
                val, dbval = self.parseline(l, lineno=i+1)
                if val is not None:
                    allvals.append(val)
                    dbvals.append(dbval)
        for a in sorted(range(len(allvals)), key=lambda x:self.calckey(allvals[x])):
            self.liststore.append(allvals[a])
            self.db.append(dbvals[a])
        self.ftime = os.stat(fname).st_mtime
        self.changed = False
        self._snapshot()

    def genline(self, i):
        r = self.liststore[i]
        d = self.db[i]
        if r[3] in (0, "0") and r[5] == self.centre and not len(d) and not (r[7] or "").strip():   # nothing to adjust
            return None
        cv = r[1].replace(" ", "")
        if not cv.startswith("k."):     # TeX matches a keyword as it is, : and all
            cv = cv.replace(":", ".")
        if r[2] > 1:
            line = "{0[0]} {1} {0[3]}[{0[2]}]".format(r, cv)
        else:
            line = "{0[0]} {1} {0[3]}".format(r, cv)

        extras = []
        if r[4]:
            extras.append(f"mrk={r[4]}")
        if r[5] != self.centre:
            extras.append(f"expand={r[5]}")
        for k, v in d.items():
            extras.append(f"{k}={v}")
        if r[7]:
            extras.append(r[7].strip())

        if extras:
            line += " % " + " ".join(extras)
        return line

    def createAdjlist(self, fname=None):
        if fname is None:
            fname = self.adjfile
        if fname is None:
            return
        count = 0
        if fname == self.adjfile and os.path.exists(fname):
            ftime = os.stat(fname).st_mtime
            if self.ftime is not None and self.ftime < ftime:
                self.readAdjlist(fname)
                return
        if not len(self.liststore):
            self.remove_file(fname)
            return
        # Only now: an empty list must not create AdjLists/ (that left a ghost of a deleted layout)
        os.makedirs(os.path.dirname(fname), exist_ok=True)
        with open(fname, "w", encoding="utf-8") as outf:
            for i in range(len(self.liststore)):
                line = self.genline(i)
                if line is not None:
                    count += 1
                    outf.write(line + "\n")
        self.ftime = os.stat(fname).st_mtime

    def cleanup(self):
        """ Of rows for the same paragraph, keep the later one (sort is stable) """
        self.sort()
        i = 1
        while i < len(self.liststore):
            if list(self.liststore[i][:3]) == list(self.liststore[i-1][:3]):
                if self.gtk is None:
                    self.liststore.delrow(i-1)
                else:
                    self.liststore.remove(self.liststore[i-1].iter)
                self.db.pop(i-1)
            else:
                i += 1

    def _createUIExtensionLines(self, i):
        r = self.liststore[i]
        d = self.db[i]
        ref = rf"{r[0]}{r[1]}={r[2]}"
        triggerItems = []

        if r[5] != self.centre:
            triggerItems.append(rf"\zexp {r[5]}\*")

        triggerItems.extend(self._getTriggersFromRow(i))

        if not triggerItems:
            return []

        res = ["", rf"\AddTrigger {ref}"]
        res.extend(["\\"+x if not x.startswith("\\") else x for x in triggerItems])
        res.append(r"\EndTrigger")
        return res

    def createTriggerlist(self, fname=None):
        if fname is None:
            fname = self.trigfile
        if fname is None:
            return
        if not len(self.liststore):
            self.remove_file(fname)
            return

        os.makedirs(os.path.dirname(fname), exist_ok=True)
        with open(fname, 'w', encoding='utf-8') as outf:
            for i in range(len(self.liststore)):
                lines = self._createUIExtensionLines(i)
                if lines:
                    outf.write("\n".join(lines))

    def remove_file(self, fname):
        try:
            os.remove(fname)
        except FileNotFoundError:
            pass  # File does not exist, no action needed
        except PermissionError:
            logger.warning(f"File {fname} is locked. Could not be deleted.")

    def reloadIfChanged(self):
        """ Re-reads the file if it was changed (or deleted) outside PTXprint since it was last read or written,
            so that a hand edit is not overwritten by the next save. Unsaved changes made in PTXprint win. """
        if self.adjfile is None or self.changed:
            return False
        exists = os.path.exists(self.adjfile)
        if self.ftime is None:
            if not exists or len(self.liststore):
                return False
        elif exists and os.stat(self.adjfile).st_mtime == self.ftime:
            return False
        logger.debug(f"{self.adjfile} changed on disk: reloading")
        if exists:
            self.readAdjlist(self.adjfile)
        else:
            self.clear()
            self.ftime = None
        return True

    def save(self):
        if self.adjfile is None:
            return False
        self.cleanup()
        self.createAdjlist()
        self.createTriggerlist()
        self._snapshot()
        # possibly loop through the poly-glot configs here and then call createChanges with 
        # the right diglot letter, L,R,A,B,C and appropriate chfile for the other config.
        chfile = self.adjfile.replace(".adj", "_changes.txt")
        # self.createChanges(chfile)
        res = self.changed
        self.changed = False
        return res

    def changeval(self, parref, doit, insert=False):
        if not isinstance(parref, str):
            r = self.liststore[parref]
            doit(r, parref)
            return
        m = refre.match(parref)
        if not m:
            return False
        cp = [m.group(1)+m.group(2), m.group(3), int((m.group(4) if m.lastindex > 2 else 1) or 1)]
        cpk = self.calckey(cp)
        i = bisect.bisect_left(self.liststore, cpk, key=self.calckey)
        if i < len(self.liststore) and self.calckey(self.liststore[i]) == cpk:
            if 0 <= i < len(self.db):
                doit(self.liststore[i], i)
        elif insert:
        # book, c:v, para, stretch, mkr, expand, comment%
            r = [cp[0], cp[1], cp[2], "0", "", self.centre, "", ""]
            self.liststore.insert(i, r)
            self.db.insert(i, {})
            r = self.liststore[i]         # since the row is turned into something else
            self.changed = True
            doit(r, i)

    def increment(self, parref, offset, mrk=None):
        def mydoit(r, i):
            v = r[3]
            mult = 1
            hasplus = "+" in v
            v = int(v.replace("+", ""))
            if v < 0:
                mult = -1
            v += offset
            if v > 0 and hasplus:
                f = "+" + str(v)
            elif v == 0 and mult:
                f = ("+" if hasplus else "") + ("-" if mult < 0 else "") + "0"
            else:
                f = str(v)
            self.liststore.set_value(r.iter, 3, f)
            if mrk is not None and not self.liststore.get_value(r.iter, 4):
                self.liststore.set_value(r.iter, 4, mrk)
            self.changed = True
        self.changeval(parref, mydoit)

    def expand(self, parref, offset, mrk=None):
        def mydoit(r, i):
            v = r[5] + offset
            self.liststore.set_value(r.iter, 5, v)
            self.changed = True
            if mrk is not None and not self.liststore.get_value(r.iter, 4):
                self.liststore.set_value(i, 4, mrk)
        self.changeval(parref, mydoit)

    def getinfo(self, parref, insert=False):
        """ returns (stretch:str, expand:int, adj line no:int) """
        res = []
        def mydoit(r, i):
            res.append(r[3])
            res.append(r[5])
            res.append(r.iter)
        self.changeval(parref, mydoit, insert=insert)
        return res

    def get_params(self):
        res = {}
        for r in self.liststore:
            # book, c:v, para:int, stretch, mkr, expand:int, comment%
            rk = f"{r[0]}{r[1].replace(':', '.')}[{r[2]}]"
            res[rk] = (r[5]/100, int(r[3]))
        return res

    def get_cache(self):
        shapes = {}
        probes = {}
        found = set()
        ckeyre = re.compile(r"([pm])(\d)")
        cvalre = re.compile(r"(\d+)([+-]\d+)?(?:@(-?[\d.]+))?")
        for i, r in enumerate(self.liststore):
            rk = f"{r[0]}{r[1].replace(':', '.')}[{r[2]}]"
            for k, v in self.db[i].items():
                if (m := ckeyre.match(k)) is None: continue
                d = int(m.group(2)) if m.group(1) == "p" else -int(m.group(2))
                n = cvalre.match(v)
                if n is None: continue
                e = int(n.group(1)) / 100
                s = int(n.group(2)) if n.group(2) else 0
                shapes[(rk, d)] = (e, s, float(n.group(3)) if n.group(3) else None)
                probes.setdefault(rk, {})[(e, s)] = d
        return shapes, probes

    shapeKeyRe = re.compile(r"^([pm])([0-2])$")
    shapeValRe = re.compile(r"^(\d+)([+-]\d+)?(?:@(-?[\d.]+))?$")

    def getSmartRow(self, parref):
        """ Page filler results for a paragraph, for making the least distorting change.
            Returns (row index, original lines, {delta: (expand:int, stretch:int, badness:float|None)},
            current delta, saved delta) or None if there is no usable data. Delta 0 is always present
            (the neutral setting, unless the filler found a better one). A delta is None if that
            setting is not one the filler found (e.g. hand edited). The saved delta is that of the
            setting when last read or saved, which is what the current PDF was made with. """
        res = []
        def mydoit(r, i):
            d = self.db[i]
            try:
                orig = int(d.get("orig", ""))
            except ValueError:
                return
            shapes = {}
            for k, v in d.items():
                m = self.shapeKeyRe.match(k)
                n = self.shapeValRe.match(str(v)) if m else None
                if n is None:
                    continue
                delta = int(m.group(2)) * (1 if m.group(1) == "p" else -1)
                shapes[delta] = (int(n.group(1)), int(n.group(2) or 0),
                                 float(n.group(3)) if n.group(3) else None)
            if 0 not in shapes:
                shapes[0] = (self.centre, 0, None)
            def findDelta(stretch, expand):
                try:
                    vals = (int(expand), int(str(stretch).replace("+", "") or 0))
                except ValueError:
                    return None
                if vals == (self.centre, 0):
                    return 0
                for delta, s in shapes.items():
                    if s[:2] == vals:
                        return delta
                return None
            currDelta = findDelta(r[3], r[5])
            saved = self.savedVals.get((r[0], r[1], r[2]))
            savedDelta = currDelta if saved is None else findDelta(*saved)
            res.append((i, orig, shapes, currDelta, savedDelta))
        self.changeval(parref, mydoit, insert=False)
        return res[0] if res else None

    def applyShape(self, rowIndex, expand, stretch, mrk=None):
        """ Sets a row's expand and stretch to the given (absolute) values """
        def mydoit(r, i):
            self.liststore.set_value(r.iter, 5, int(expand))
            self.liststore.set_value(r.iter, 3, f"{stretch:+d}" if stretch else "0")
            if mrk is not None and not self.liststore.get_value(r.iter, 4):
                self.liststore.set_value(r.iter, 4, mrk)
            self.changed = True
        self.changeval(rowIndex, mydoit)

    def _setTriggersInComment(self, key, comment, triggers):

        # remove existing trig=... tokens, then append normalized list
        base = re.sub(rf"(?:^|\s){key}=[^\s]+", "", comment or "").strip()
        trigPart = " ".join(f"{key}={t}" for t in triggers)
        if base and trigPart:
            return base + " " + trigPart
        return base or trigPart

    def _getTriggersFromRow(self, i):
        d = self.db[i]
        return [v for k, v in d.items() if k.startswith("trig")]

    def getTriggers(self, parref, key="trig"):
        res = []
        def mydoit(r, i):
            res.extend(self._getTriggersFromRow(i))
        self.changeval(parref, mydoit, insert=False)
        return res

    def addTrigger(self, parref, content, append=True, enabled=True, insert=True, key="trig"):
        def mydoit(r, i):
            if append:
                triggers = set(self._getTriggersFromRow(i))
            else:
                triggers = set()
            l = len(triggers)
            if content is None:
                triggers.clear()
            elif isinstance(content, (list, tuple)):
                if enabled:
                    triggers.update(content)
                else:
                    triggers.difference_update(content)
            elif enabled:
                triggers.add(content)
            else:
                triggers.discard(content)
            if len(triggers) != l:
                for k, v in list(self.db[i].items()):
                    if k.startswith(key):
                        del self.db[i][k]
                for j, t in enumerate(sorted(triggers)):
                    k = key if j == 0 else key+str(j)
                    self.db[i][k] = t
                r[6] = " ".join(f"{k}={v}" for k, v in self.db[i].items())
                self.changed = True
        self.changeval(parref, mydoit, insert=insert)

    def setdb(self, parref, key, value, insert=True):
        def mydoit(r, i):
            d = self.db[i]
            if key in d and value is None:
                del d[key]
            elif value is not None:
                d[key] = value
            r[6] = " ".join(f"{k}={v}" for k, v in d.items())
        self.changeval(parref, mydoit, insert=insert)

