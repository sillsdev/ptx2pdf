
from ptxprint.utils import cachedData, opendata, datafile, pycodedir, regex_localiser, nonSpacingScripts
from usfmtc.reference import RefList, RefRange, Ref
from ptxprint.unicode.ducet import get_sortkey, SHIFTTRIM, tailored, get_ces
from usfmtc.versification import cached_versification
from unicodedata import normalize
from functools import reduce
import xml.etree.ElementTree as et
import regex
import re, os, gc
import logging

logger = logging.getLogger(__name__)

class WordForm:
    def __init__(self, stem, prefix, suffix):
        self.stem = stem
        self.prefices = prefix if prefix is None else set([prefix])
        self.suffices = suffix if suffix is None else set([suffix])

    def __str__(self):
        res = []
        if self.prefices is not None:
            res.append("(?:"+"|".join(sorted(self.prefices, key=len))+")")
        res.append(self.stem)
        if self.suffices is not None:
            res.append("(?:"+"|".join(sorted(self.suffices, key=len))+")")
        return "".join(res)

    def merge(self, stem, prefix, suffix):
        if self.stem != stem:
            return False
        matchpref = (prefix is None and self.prefices is None) or \
                    (self.prefices is not None and prefix in self.prefices)
        matchsuff = (suffix is None and self.suffices is None) or \
                    (self.suffices is not None and suffix in self.suffices)
        # Adding to a form with no suffix (or prefix) would make one required, losing the bare
        # form: that needs a form of its own
        if matchpref and not matchsuff:
            if suffix is not None and self.suffices is not None:
                self.suffices.add(suffix)
                return True
        elif not matchpref and matchsuff:
            if prefix is not None and self.prefices is not None:
                self.prefices.add(prefix)
                return True
        elif matchpref and matchsuff:
            return True
        return False

class WordForms:
    def __init__(self, stem):
        self.stem = stem
        self.forms = []

    def __str__(self):
        return "(?:"+"|".join([str(f) for f in self.forms] + [self.stem])+ ")"

    def merge(self, stem, prefix, suffix):
        if prefix is None and suffix is None:
            return True
        for f in self.forms:
            if f.merge(stem, prefix, suffix):
                break
        else:
            self.forms.append(WordForm(stem, prefix, suffix))


class NoBook:
    """ The context (book names, collation) when there's no project's ParatextSettings """
    @classmethod
    def getLocalBook(cls, s, level=0):
        return ""

    @classmethod
    def getCollation(cls):
        return None

    @classmethod
    def getIndexList(cls):
        return None

def usfmmark(ref, txt):
    if ref.mark == "+":
        return r"\+it {}\+it*".format(txt)
    return (ref.mark or "") + txt

engvrs = None

def revrsf(ref, vrsf):
    global engvrs
    if vrsf is None:
        return ref
    if engvrs is None:
        engvrs = cached_versification("eng")
    vrs = cached_versification(vrsf)

    def _rvrs(r):
        oref = engvrs.remap(r, None, reverse=True)
        res = vrs.remap(oref, None)
        return res

    if isinstance(ref, (list, RefList)):
        res = RefList([_rvrs(r) for r in ref])
    elif isinstance(ref, RefRange):
        res = RefRange(_rvrs(ref.first), _rvrs(ref.last))
    else:
        res = _rvrs(ref)
    return res

class BaseXrefs:
    template = "\\x - \\cat strongs\\cat*\\xo {colnobook}\u00A0\\xt {refs}\\x*"
    #addsep = Environment(booksep="; ", chapsep=";\u200A", versesep=",\u200A", bookspace="\u2000", mark=usfmmark)
    #dotsep = Environment(cvsep=".", nochap=True)

    def __init__(self, scriptenv, rtl=False, shortrefs=False):
        if scriptenv is not None:
            self.env = scriptenv.copy(booksep="; ", chapsep=";\u200B", versesep=",\u200B", bookspace="\u00A0", mark=usfmmark)
        if rtl:
            self.env.booksep="\u061B "
            self.env.chapsepchaps="\u061B\u200B"
        logger.debug(self.env)
        self.rtl = rtl
        self.shortrefs = shortrefs


class XrefFileXrefs(BaseXrefs):
    def __init__(self, xrfile, filters, env=None, context=None, listsize=0, rtl=False, shortrefs=False):
        super().__init__(env, rtl, shortrefs=shortrefs)
        self.filters = filters
        self.xrlistsize = listsize
        self.xrefdat = cachedData(xrfile, self.readdat)
        # kept in the (cached) data, since readdat isn't called when the cache is used
        self.xrefcopyright = self.xrefdat.get(" copyright", None)

    def readdat(self, inf):
        xrefdat = {}
        for l in inf.readlines():
            if '=' in l:
                (k, v) = l.split("=", maxsplit=1)
                if k.strip().lstrip("\ufeff").lower() in ("attribution", "copyright"):     # (a BOM before the first line)
                    xrefdat[" copyright"] = v.strip()     # can't clash with a book code
                continue
            v = RefList()
            for d in re.sub(r"[{}]+", "", l).split():
                if not d.strip():
                    continue
                v.extend(RefList(d.replace(" ", ";").replace(".", " "), marks="+", strict=False))
            if not len(v):          # a blank line
                continue
            k = v.pop(0)
            xrefdat.setdefault(k.first.book, {})[k] = v
        return xrefdat

    def _addranges(self, results, usfm):
        for ra in usfm.bridges.values():
            acc = RefList()
            for r in ra:
                if r in results:
                    acc.extend(results[r])
                    del results[r]
            if len(acc):
                results[ra] = acc
                logger.debug(f"{ra=} {acc=}")

    def process(self, bk, triggers, owner, usfm=None, vrsf=None):
        results = {}
        for k, v in self.xrefdat.get(bk, {}).items():
            outl = RefList(v[0])
            if len(v) > 1 and self.xrlistsize > 1:
                outl = sum(v[1:self.xrlistsize], outl)
            results[k] = outl
        if usfm is not None:
            self._addranges(results, usfm)
        if len(results):
            nbenv = self.env.copy(nobook=True)
            for k, v in sorted(results.items()):
                if isinstance(v, list):
                    v = RefList(v)
                if self.filters is not None:
                    v[:] = [r for r in v if r.first.book in self.filters]
                v.simplify()
                if not len(v):
                    continue
                kf = revrsf(k, vrsf)
                shortref = str(k.first.verse) if k.first.verse == k.last.verse else "{}-{}".format(k.first.verse, k.last.verse)
                info = {
                    "colnobook":    revrsf(k, vrsf).str(env=nbenv) if not self.shortrefs else shortref,
                    "refs":         revrsf(v, vrsf).str(env=self.env, level=2)
                }
                triggers[kf] = triggers.get(kf, "") + self.template.format(**info)
        return triggers


class StandardXrefs(XrefFileXrefs):
    def readdat(self, inf):
        results = {}
        for l in inf.readlines():
            d = l.strip().split("|")
            v = [RefList(s, strict=False) for s in d]
            results.setdefault(v[0][0].first.book, {})[v[0][0]] = RefList(v[1:])
        return results


def lenientRefList(text, where, **kw):
    """ The references in a cross-reference list entry, leaving out any part that isn't a
        reference, so that one mistake in a long list doesn't stop every print that uses it. """
    try:
        return RefList(text, strict=False, **kw)
    except (SyntaxError, ValueError):
        pass
    res = RefList()
    context = None
    for piece in text.split(";"):
        piece = piece.strip()       # RefList can't parse a leading space
        if not piece:
            continue
        try:
            refs = RefList(piece, context=context, strict=False, **kw)
        except (SyntaxError, ValueError) as e:
            logger.warning(f"Cross-references for {where}: leaving out '{piece}' from '{text}': {e}")
            continue
        if len(refs):
            res.extend(refs)
            context = refs[-1].last
    return res

class RefGroup(list):
    pass

class XMLXrefs(BaseXrefs):
    def __init__(self, xrfile, filters, localfile=None, ptsettings=None, env=None,
                 context=None, listsize=None, shownums=True, rtl=False, shortrefs=False):
        super().__init__(env, rtl=rtl, shortrefs=shortrefs)
        self.filters = filters
        self.context = context or NoBook
        self.strongsfilter = None       # only Strong's lists restrict which entries to show
        self.shownums = shownums
        self.xmldat = cachedData(xrfile, self.readxml)
        self.ptsettings = ptsettings

    def _unpackxml(self, xr, where):
        a = []
        for e in xr:
            st = e.get('strongs', None)
            if e.tag == "ref" and e.text is not None:
                r = lenientRefList(e.text, where, marks=("+", "\u203A"))
                if len(r):
                    a.append((st, e.get('style', None), r))
            elif e.tag == "refgroup":
                g = RefGroup(self._unpackxml(e, where))
                if len(g):
                    a.append((st, None, g))
        return a

    def simplify(self, groups):
        results = []
        for g in groups:
            if isinstance(g[2][0], (Ref, RefRange)):
                # demote top level ref under implicit refgroup
                self._updatedat(results, [(None, None, [g])], None)
            else:
                self._updatedat(results, [g], None)
        return results

    def readxml(self, inf):
        doc = et.parse(inf)
        xmldat = {}
        for xr in doc.findall('.//xref'):
            k = RefList(xr.get('ref'))[0]
            a = self._unpackxml(xr, xr.get('ref'))
            if len(a):
                xmldat.setdefault(k.first.book, {})[k.first] = self.simplify(a)
        return xmldat

    def _updatedat(self, newdat, dat, newr):
        if len(newdat) == 0:
            newdat.extend(dat)
            return
        newtemp = {v[0]:v for v in newdat}
        temp = {v[0]:v for v in dat}
        for k, v in temp.items():
            if k in newtemp:
                t = {x[0]: x for x in v[2]}
                for s in newtemp[k][2]:
                    if s[0] in t:
                        s[2].extend(t[s[0]][2])
                        del t[s[0]]
                for sk, sv in t.items():
                    newtemp[k][2].append(sv)
            else:
                newdat.append(v)
        if newr is not None:
            for r in newdat:
                try:
                    r[2].remove(newr)
                except ValueError:
                    continue

    def _addranges(self, dat, usfm, ref=None):
        for ra in usfm.bridges.values() if ref is None else [ref]:
            if ra in dat:
                continue
            newdat = []
            for r in ra:
                if r in dat:
                    self._updatedat(newdat, dat[r], r)
                    del dat[r]
            if len(newdat):
                dat[ra] = sorted(newdat, key=lambda x:0 if x[0] is None else int(x[0].lstrip("GH")))

    def _procnested(self, xr, baseref, vrsf=None):
        a = []
        for e in sorted(xr, key=lambda n:("", 0, []) if n is None or n[0] is None else (n[0][0], int(n[0][1:]), n)):
            st = e[0]
            if st is not None and self.strongsfilter is not None and st not in self.strongsfilter:
                continue
            s = '\\xts|strongs="{}" align="r"\\*\\nobreak\u2006'.format(st.lstrip("GH")) if st is not None and self.shownums else ""
            if isinstance(e[2], RefList):
                r = e[2]
                if self.filters is not None:
                    r = RefList([f for f in r if f.first.book in self.filters])
                r.simplify()
                rs = revrsf(r, vrsf).str(env=self.env, level=2, context=baseref.last, start="verse")
                if len(rs) and e[1] in ('backref', 'crossref'):
                    a.append(s + "\\+xti " + rs + "\\+xti*")
                elif len(rs):
                    a.append(s + rs)
            else:
                if len(e[2]) > 1 or (len(e[2]) and e[2][0][0] is not None):
                    a.append(s + "[" + self._procnested(e[2], baseref) + "]")
                elif len(e[2]):
                    a.append(s + self._procnested(e[2], baseref))
        return r"\space ".join(a)

    def process(self, bk, triggers, owner, usfm=None, vrsf=None):
        xmldat = self.xmldat.get(bk, {})
        if len(xmldat):
            if usfm is not None:
                self._addranges(xmldat, usfm)
            nbkenv = self.env.copy(nobook=True)
            for k, v in xmldat.items():
                res = self._procnested(v, k, vrsf=vrsf)
                kf = revrsf(k, vrsf)
                shortref = str(kf.verse) if k.first.verse == k.last.verse else "{}-{}".format(kf.verse, revrsf(k.last, vrsf).str(kf.first, env=nbkenv))
                #kref = usfm.bridges.get(k, k) if usfm is not None else k
                if len(res):
                    info = {
                        "colnobook":    revrsf(k, vrsf).str(env=nbkenv) if not self.shortrefs else shortref,
                        "refs":         res,
                        "brtl":         r"\beginR" if self.rtl else "",
                        "ertl":         r"\endR" if self.rtl else ""
                    }
                    triggers[kf] = triggers.get(kf, "") + self.template.format(**info)
        return triggers


components = [
    ("c_strongsSrcLg", r"\w{_lang} {lemma}\w{_lang}*", "lemma"),
    ("c_strongsTranslit", r"\wl {translit}\wl*", "translit"),
    ("c_strongsRenderings", r"\k {_defn}\k*;", "_defn"),
    ("c_strongsDefn", r"{trans};", "trans"),
    ("c_strongsNotes", r"{notes};", "notes"),
    ("c_strongsKeyVref", r"\xt $a({head})\xt*", "head")
]

class StrongsXrefs(XMLXrefs):
    def __init__(self, xrfile, filters, localfile=None, ptsettings=None, env=None,
                 context=None, shownums=True, rtl=False, shortrefs=False, wanal=None):
        super().__init__(xrfile, filters, localfile=localfile, ptsettings=ptsettings, env=env,
                 context=context, shownums=shownums, rtl=rtl, shortrefs=shortrefs)
        self.regexes = {}
        self.btmap = None
        self.revwds = None
        self.strongs = None
        self.lang = None
        self.wfi = {}
        if localfile is not None or wanal is not None:
            self.loadlocal(localfile, addfilter=True, wordanalysisfile=wanal)
            logger.debug("strongsfilter="+str(self.strongsfilter))
        else:
            self.strongsfilter = None

    def simplify(self, groups):
        return groups

    def getstrongs(self, ref):
        if ref.first != ref.last and ref not in self.xmldat[ref.first.book] and ref.last.verse < 200:
            self._addranges(self.xmldat[ref.first.book], None, ref=ref)
        return [x[0] for x in self.xmldat.get(ref.first.book, {}).get(ref,[])]

    def loadinfo(self, lang):
        if lang is None:
            lang = 'und'
        if self.btmap is not None and len(self.btmap) and lang == self.lang:
            return
        with opendata(os.path.join(pycodedir(), "xrefs", "strongs_info.xml"), binary=True) as inf:
            strongsdoc = et.parse(inf)
        self.lang = lang
        if self.strongs is None:
            self.strongs = {}
            self.btmap = {}
        for s in strongsdoc.findall(".//strong"):
            sref = s.get('ref')
            le = s.find('.//trans[@{{http://www.w3.org/XML/1998/namespace}}lang="{}"]'.format(self.lang))
            self.strongs.setdefault(sref, {}).update({k: s.get(k) for k in ('btid', 'lemma', 'head', 'translit')})
            self.btmap[s.get('btid')] = sref
            if le is not None:
                d = le.get('gloss', None)
                self.strongs[sref]['def'] = [d] if d is not None else None
                self.strongs[sref]['trans'] = le.text or ""
            else:
                self.strongs[sref]['def'] = None
                self.strongs[sref]['trans'] = ""

    def _readWordAnalysis(self, fname):
        self.wfi = {}
        doc = et.parse(fname)
        for e in doc.findall(".//Analysis"):
            d = {}
            for l in e.findall("Lexeme"):
                (t, v) = l.text.split(":")
                d.setdefault(t, []).append(v)
            stem = "".join(d.get('Stem', [])) or None
            prefix = "".join(d.get('Prefix', [])) or None
            suffix = "".join(d.get('Suffix', [])) or None
            if stem is not None:
                if stem not in self.wfi:
                    self.wfi[stem] = WordForms(stem)
                self.wfi[stem].merge(stem, prefix, suffix)

    def _readTermRenderings(self, localfile, strongs, revwds, btmap, key, nkey="notes", addfilter=False):
        if addfilter:
            self.strongsfilter = set()
        localdoc = et.parse(localfile)
        for r in localdoc.findall(".//TermRendering"):
            rid = normalize('NFC', r.get("Id"))
            rend = r.findtext('Renderings')
            if rid not in btmap or rend is None or not len(rend):
                continue
            st = btmap[rid]
            if addfilter:
                self.strongsfilter.add(st)
            strongs[st][key] = rend.split("||")
            rdesc = (r.findtext('Notes') or "").strip()
            if len(rdesc):
                strongs[st][nkey] = rdesc
            if revwds is not None:
                for w in strongs[st][key]:
                    revwds.setdefault(w.lower(), set()).add(st)

    def loadlocal(self, localfile, addfilter=False, wordanalysisfile=None):
        self.loadinfo(self.lang)
        if self.revwds is not None:
            return
        self.revwds = {}
        if localfile is not None:
            self._readTermRenderings(localfile, self.strongs, self.revwds, self.btmap, 'local', addfilter=addfilter)
        if wordanalysisfile is not None:
            self._readWordAnalysis(wordanalysisfile)

    def addregexes(self, st, script=None):
        if self.strongs is None:
            return ""
        wds = self.strongs.get(st,{}).get('local', [])

        def wordre(t, first):
            """ the regex for one word of a rendering: *x and x* allow anything before / after it
                (else it must be a whole word); the first word may have known word forms """
            r = ""
            p = ""
            if not t.startswith("*"):
                r = r"\bb"
            else:
                t = t[1:]
            if not t.endswith("*"):
                p = r"\ba"
            else:
                t = t[:-1]
            if script in nonSpacingScripts and "\u200B" not in t:
                y = regex.split(r"((?=\p{{sc={}}})\p{{L}}\p{{M}}*)".format(script), t)
                for j in range(2, len(y)-2, 2):
                    if y[j] == "":
                        y[j] = "[\u200B]?"
                t = "".join(y)
            if first and t in self.wfi:  # test for word forms
                s = str(self.wfi[t])
            else:
                s = t.replace("*", r"\w*")
            return r + s + p

        reg = []
        for w in wds:
            pending = ""
            nwords = 0
            for b in re.sub(r"\(.*?\)", "", w).split():
                t = b.strip()
                if t == "**":           # any number of words (each brings its own space)
                    pending += r"(?:\s+\w+)*"
                    continue
                elif t == "*":          # perhaps a word
                    pending += r"(?:\s+\w+)?"
                    continue
                if "/" in t:            # two words in either order
                    (a, c) = t.split("/", 1)
                    wa, wc = wordre(a, nwords == 0), wordre(c, False)
                    part = r"(?:{0}\s+{1}|{1}\s+{0})".format(wa, wc)
                else:
                    part = wordre(t, nwords == 0)
                pending += (r"\s+" if nwords else "") + part
                nwords += 1
            reg.append(pending)
        res = "(" + "|".join(sorted(reg, key=lambda s:(-len(s), s))) + ")" if len(reg) else ""
        res = regex_localiser(res, script=script)
        logger.debug(f"strongs regexes {st} = {res}")
        self.regexes[st] = res
        return res

    def generateStrongsIndex(self, bkid, cols, outfile, onlylocal, view):
        lang = view.get('fcb_strongsMajorLg')
        self.loadinfo(lang)
        fallback = view.get("fcb_strongsFallbackProj")
        if fallback is not None and fallback and fallback != "None":
            fallbackprj = view.prjTree.findProject(fallback)
            if fallbackprj is not None:
                fallbackfile = os.path.join(fallbackprj.path, "TermRenderings.xml")
                if os.path.exists(fallbackfile):
                    self._readTermRenderings(fallbackfile, self.strongs, None, self.btmap, 'def')
        title = view.getvar("index_book_title", dest="strongs") or "Strong's Index"
        with open(outfile, "w", encoding="utf-8") as outf:
            outf.write("\\id {0} Strong's based terms index\n\\h {1}\n\\NoXrefNotes\n\\strong-s\\*\n\\mt1 {1}\n".format(bkid, title))
            outf.write("\\onebody\n" if cols == 1 else "\\twobody\n")
            wc = view.get("fcb_strongswildcards") 
            for a in ('Hebrew', 'Greek'):
                if (view.get("c_strongsHeb") and a == 'Hebrew') or (view.get("c_strongsGrk") and a == 'Greek'):
                    hdr = ("\n\\mt2 {}\n\\p\n".format(view.getvar("{}_section_title".format(a.lower()), dest="strongs") or a))
                    for k, v in sorted(self.strongs.items(), key=lambda x:int(x[0][1:])):
                        if not k.startswith(a[0]):
                            continue
                        d = v.get('local', v.get('def', None) if not onlylocal else None)
                        if d is None:
                            if not onlylocal:
                                d = []
                            else:
                                continue
                        d = ", ".join(s.strip() for s in d)
                        if view.get("c_strongsNoComments"):
                            d = re.sub(r"\(.*?\)", "", d)
                        if wc in ("remove", "hyphen"):
                            d = d.replace("*", "" if wc == "remove" else "-")
                        if hdr:
                            outf.write(hdr)
                            hdr = ""
                        v["_defn"] = d
                        bits = [r"\{_marker} \bd {_key}\bd*"] + [cv for ck, cv, ct in components if view.get(ck) and v.get(ct, "")]
                        if bits[-1][-1] == ";":
                            bits[-1] = bits[-1][:-1]
                        outf.write(" ".join(bits).format(_key=k[1:], _lang=a[0].lower(), _marker="li", **v) + "\n")
            if self.revwds is not None and len(self.revwds) and view.get("c_strongsNdx"):
                tailoring = self.context.getCollation()
                ducet = tailored(tailoring.text) if tailoring else None
                ldmlindices = self.context.getIndexList()
                indices = None if ldmlindices is None else sorted([c.lower() for c in ldmlindices], key=lambda s:(-len(s), s))
                lastinit = ""
                outf.write("\n\\mt2 {}\n".format(view.getvar("reverse_index_title", dest="strongs") or "Index"))
                for k, v in sorted(self.revwds.items(), key=lambda x:get_sortkey(x[0].replace("*",""), variable=SHIFTTRIM, ducet=ducet)):
                    for a, b in (("G", "Grk"), ("H", "Heb")):
                        if not view.get("c_strongs{}".format(b)):
                            v = set((s for s in v if not s.startswith(a)))
                    if indices is None:
                        ces = next(get_ces(k))
                        init = ces.split(b"\000")[0]
                    else:
                        for i in range(len(k)):
                            for s in indices:
                                if k[i:].startswith(s):
                                    init = s
                                    break
                            else:
                                continue
                            break
                    if init != lastinit:
                        outf.write("\n\\m\n")
                        lastinit = init
                    outf.write("{}\u200A({}) ".format(k, ", ".join(sorted(v, key=lambda s:(int(s[1:]), s[0]))))) 
            outf.write("\n\\singlecolumn\n\\strong-e\\*\n")


xreftypes = {
    ".xre": StandardXrefs,
    ".xml": XMLXrefs,
    ".xrf": XrefFileXrefs
}
class Xrefs:
    def __init__(self, parent, filters, prjdir, xrfile, listsize, source, localfile, showstrongsnums, shortrefs):
        self.parent = parent
        self.prjdir = prjdir
        self.template = "\n\\AddTrigger {book}{dotref}\n\\x - \\xo {colnobook}\u00A0\\xt {refs}\\x*\n\\EndTrigger\n"
        if not parent.ptsettings.hasLocalBookNames:
            usfms = parent.printer.get_usfms()
            usfms.makeBookNames()
            pts = parent.ptsettings
            pts.bookStrs = dict(usfms.booknames.booknames)     # book -> its names (as read_bookNames)
            pts.bkNames = {k: v for k, v in usfms.booknames.bookstrings.items() if v}    # name prefix -> book
            pts.hasLocalBookNames = True        # so this is only done once
            if getattr(pts, 'refenv', False):   # already made from the old names
                pts.refenv.setBookNames(pts.bookStrs, pts.bkNames)
        rtl = parent['document/ifrtl'] == 'true'
        logger.debug(f"Source: {source}, {rtl=}")
        self.env = parent.printer.getRefEnv().copy()
        self.env.verseid = parent.printer.getvar('verseident') or "v"
        if source.startswith("strongs"):
            self.xrefs = getattr(parent.printer, 'strongs', None)
            if self.xrefs is None:
                self.xrefs = StrongsXrefs(os.path.join(pycodedir(), 'xrefs', "strongs.xml"), filters,
                        localfile, env=self.env, context=parent.ptsettings,
                        shownums=showstrongsnums, rtl=rtl, shortrefs=shortrefs)
        else:
            testf = os.path.join(pycodedir(), 'xrefs', source) if xrfile is None else xrfile
            fp = datafile(testf)
            if fp is not None:
                base = testf[:-3] if testf.endswith(".gz") else testf     # the type is by name.xml etc.
                t = xreftypes.get(os.path.splitext(base)[1], None)
            else:
                for a, at in xreftypes.items():
                    fp = datafile(testf + a)
                    if fp is not None:
                        t = at
                        break
                else:
                    t = None
            self.xrefs = t(fp, filters, env=self.env, context=parent.ptsettings,
                        listsize=listsize, rtl=rtl, shortrefs=shortrefs) if t is not None else None
        gc.collect()

    def process(self, bk, triggers, usfm=None):
        if self.parent.ptsettings.versification is not None and self.parent.ptsettings.versification != "eng":
            vrsf = os.path.join(self.parent.printer.project.path, self.parent.ptsettings.versification)
        else:
            vrsf = None
        if usfm is not None:
            usfm.addorncv()
        if self.xrefs is not None:
            logger.debug(f"Processing xrefs for {bk}")
            return self.xrefs.process(bk, triggers, self, usfm=usfm, vrsf=vrsf)
        return triggers

