""" Config templates: ready-made layouts that a new configuration can start from.
    See docs/dev/template_plan.md. """

import os, re, json, logging, zipfile, configparser
from shutil import rmtree, copyfile, copytree
from ptxprint.utils import _, appdirs, getResourcesDir

logger = logging.getLogger(__name__)

# Files a template never passes on to a config: they belong to one project's text
_skiptemplatefiles = re.compile(r"(?i)(\.piclist$|^PicLists$|^AdjLists$|\.adj$|^picChecks\.txt$|^ptxprint_override\.cfg$)")
_templateonly = ("template.json", "preview.png")


class Template:
    """ One template: a folder holding a ptxprint.cfg and the files that go with it. """

    def __init__(self, tid, path, source="user"):
        self.id = tid
        self.path = path
        self.source = source
        self.meta = self._readMeta()

    def _readMeta(self):
        """ The template's description from its template.json, or {} if it has none we can read. """
        jpath = os.path.join(self.path, "template.json")
        if not os.path.exists(jpath):
            return {}
        try:
            with open(jpath, encoding="utf-8-sig") as inf:
                res = json.load(inf)
        except (OSError, ValueError) as e:
            logger.warning(f"Can't read template description {jpath}: {e}")
            return {}
        if not isinstance(res, dict):
            logger.warning(f"Template description {jpath} is not a JSON object")
            return {}
        return res

    @property
    def name(self):
        return self.meta.get("name", None) or self.id

    @property
    def description(self):
        return self.meta.get("description", None) or ""

    @property
    def preview(self):
        res = os.path.join(self.path, "preview.png")
        return res if os.path.exists(res) else None

    def __repr__(self):
        return f"Template({self.id!r}, {self.path!r}, {self.source!r})"

    def files(self):
        """ The names of the files and folders in this template that go into a config made from it """
        res = []
        for f in sorted(os.listdir(self.path)):
            if f in _templateonly or _skiptemplatefiles.search(f):
                continue
            res.append(f)
        return res

    def copyTo(self, cfgpath):
        """ Puts this template's files into the config folder cfgpath, ready to be made into
            a config of a project. Returns the path of the config's ptxprint.cfg. """
        for f in self.files():
            srcp = os.path.join(self.path, f)
            if os.path.isdir(srcp):
                copytree(srcp, os.path.join(cfgpath, f), dirs_exist_ok=True)
            else:
                copyfile(srcp, os.path.join(cfgpath, f))
        cfgfile = os.path.join(cfgpath, "ptxprint.cfg")
        config = configparser.ConfigParser(interpolation=None)
        with open(cfgfile, encoding="utf-8-sig", errors="ignore") as inf:
            config.read_file(inf)
        # these say which project and config it is, and the project fills them in
        for sect in ("config", "project"):
            if not config.has_section(sect):
                config.add_section(sect)
        with open(cfgfile, "w", encoding="utf-8") as outf:
            config.write(outf)
        return cfgfile


def shippedTemplatesDir():
    """ The folder of templates that ship with PTXprint, or None if there is none. """
    rdir = getResourcesDir()
    if rdir is None:
        return None
    return os.path.join(rdir, "templates")

def userTemplatesDir(create=False):
    """ The folder of templates the user saved or installed. """
    res = os.path.join(appdirs.user_data_dir("ptxprint", "SIL"), "templates")
    if create:
        os.makedirs(res, exist_ok=True)
    return res


class TemplateList:
    """ The templates available, by id. A user template replaces a shipped one with the same id. """

    def __init__(self, dirs=None):
        if dirs is None:
            dirs = [(shippedTemplatesDir(), "shipped"), (userTemplatesDir(), "user")]
        self.templates = {}
        for d, source in dirs:
            self._addDir(d, source)

    def _addDir(self, tdir, source):
        """ Adds every template in tdir, replacing any found earlier with the same id. """
        if tdir is None or not os.path.isdir(tdir):
            return
        for tid in os.listdir(tdir):
            p = os.path.join(tdir, tid)
            if os.path.isdir(p) and os.path.exists(os.path.join(p, "ptxprint.cfg")):
                self.templates[tid] = Template(tid, p, source)

    def find(self, tid):
        """ The template with this id, or None. """
        if not tid:
            return None
        return self.templates.get(tid, None)

    def list(self):
        """ All the templates, in order of their names. """
        return sorted(self.templates.values(), key=lambda t: t.name.casefold())


def _memberParts(name):
    """ The folder path of a zip member as a list of names. Raises ValueError for a path
        that could be written outside the folder it is expanded into. """
    if name.startswith("/") or name.startswith("\\") or re.match(r"^[A-Za-z]:", name):
        raise ValueError(_("Add-on member {} has an absolute path").format(name))
    parts = [p for p in re.split(r"[\\/]", name) if p not in ("", ".")]
    if ".." in parts:
        raise ValueError(_("Add-on member {} points outside the add-on").format(name))
    if any(re.match(r"^[A-Za-z]:", p) for p in parts):
        raise ValueError(_("Add-on member {} names a drive").format(name))
    return parts

def installAddon(zippath, destroot=None):
    """ Installs the templates in an add-on zip into the user's data folder, replacing any
        already installed with the same ids. Returns the ids installed. Raises ValueError,
        having installed nothing, if the file is not a usable add-on. """
    if destroot is None:
        destroot = appdirs.user_data_dir("ptxprint", "SIL")
    if not os.path.isfile(zippath) or not zipfile.is_zipfile(zippath):
        raise ValueError(_("{} is not a zip file").format(zippath))
    with zipfile.ZipFile(zippath) as zf:
        jobs = {}       # id -> [(member, path parts inside the template)]
        ignored = set()
        for info in zf.infolist():
            parts = _memberParts(info.filename)
            if not len(parts):
                continue
            if parts[0] != "templates":
                ignored.add(parts[0])
                continue
            if len(parts) < 2 or (len(parts) == 2 and not info.is_dir()):
                if len(parts) == 2:
                    logger.warning(f"Ignoring {info.filename} in {zippath}: it is in no template folder")
                continue
            entries = jobs.setdefault(parts[1], [])
            if not info.is_dir():
                entries.append((info, parts[2:]))
        for f in sorted(ignored):
            logger.warning(f"Ignoring unknown folder {f} in add-on {zippath}")
        if not len(jobs):
            raise ValueError(_("{} holds no templates").format(zippath))
        tdir = os.path.join(destroot, "templates")
        for tid, entries in jobs.items():
            if not any(e[1] == ["ptxprint.cfg"] for e in entries):
                logger.warning(f"Template {tid} in {zippath} has no ptxprint.cfg")
            dest = os.path.join(tdir, tid)
            if os.path.exists(dest):
                rmtree(dest)
            os.makedirs(dest, exist_ok=True)
            for info, parts in entries:
                outpath = os.path.join(dest, *parts)
                os.makedirs(os.path.dirname(outpath), exist_ok=True)
                with zf.open(info) as inf, open(outpath, "wb") as outf:
                    outf.write(inf.read())
    return list(jobs.keys())
