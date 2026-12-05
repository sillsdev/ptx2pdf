
import os
from shutil import copytree
from dataclasses import dataclass
from ptxprint.ptsettings import ParatextSettings
import logging

logger = logging.getLogger(__name__)

@dataclass
class ProjectDir:
    prjid: str
    guid: str
    path: str

@dataclass
class ConfigDir:
    cfgid: str
    path: str

NullConfigDir = ConfigDir("", "")

class ProjectList:
    def __init__(self):
        self.treedirs = []
        self.projects = {}      # indexed by guid

    def __len__(self):
        return len(self.projects)

    def addTreedir(self, path):
        path = os.path.abspath(path)
        if path in self.treedirs:
            return False
        try:
            sdir = os.listdir(path)
        except FileNotFoundError:
            return False
        self.treedirs.append(path)

        for d in sdir:
            p = os.path.join(path, d)
            if not os.path.isdir(p):
                continue
            if "." in d:
                name = d[:d.index(".")]
            else:
                name = d
            addme = False
            guid = None
            for a in ('Settings.xml', 'ptxSettings.xml'):
                if os.path.exists(os.path.join(p, a)):
                    with open(os.path.join(p, a), encoding="utf-8") as inf:
                        addme = True
                        guid = None
                        for l in inf.readlines():
                            if '<TranslationInfo>' in l:
                                if 'ConsultantNotes:'  in l or 'StudyBibleAdditions:' in l:
                                    addme = False
                            if '<Guid>' in l:
                                guid = l[l.find("<Guid>")+6:l.rfind("<")]
            if guid is None:
                if any(x.lower().endswith("sfm") and not os.path.isdir(os.path.join(p, x)) for x in os.listdir(p)):
                    addme = True
                if addme:
                    pt = ParatextSettings(p)
                    guid = pt['Guid']
                    if pt.saveme:
                        pt.saveAs(os.path.join(p, "ptxSettings.xml"))
            if addme:
                self.addProject(name, p, guid)
        for s in ("_projectById", "_PTXprint"):
            p = os.path.join(path, s)
            if os.path.exists(p):
                self.addTreedir(p)
        if os.path.basename(path) in ("_projectById", "_PTXprint"):
            # these live in a Paratext projects folder, where e.g. a polyglot's other projects are
            self.addTreedir(os.path.dirname(path))
        return True

    def addProject(self, prjid, path, guid):
        pt = None
        if guid is None:
            pt = ParatextSettings(path)
            guid = pt['Guid']
        if guid in self.projects:
            if self.projects[guid].path != path:
                if pt is None:
                    pt = ParatextSettings(path)
                guid = pt.createGuid()
                pt.saveAs(os.path.join(path, 'ptxSettings.xml'))
        p = ProjectDir(prjid, guid, path)
        logger.debug(f"Adding project {p}")
        self.projects[guid] = p
        return p

    def getProject(self, guid, name=None):
        p = self.projects.get(guid, None)
        logger.debug(f"Seeking project {guid} found {p}")
        if p is None:
            return self.findProject(name)
        return Project(p)

    def projectList(self):
        return sorted(self.projects.values(), key=lambda s:(s.prjid.lower(), s.path, s.guid))

    def findProject(self, prjid):
        if prjid is None or not len(prjid):
            return None
        for t in self.treedirs:
            p = os.path.join(t, prjid)
            for g, v in self.projects.items():
                if v.path == p:
                    return Project(v)
        return None

    def findFile(self, fname):
        for t in self.treedirs:
            p = os.path.join(t, fname)
            if os.path.exists(p):
                return p
        return None

    def _ensure_readme(self, folder):
        readme_text = \
        """This folder contains (downloaded) resource projects for PTXprint. These projects
are NOT visible in Paratext, but appear in purple in the list of selectable projects 
in PTXprint. You may safely delete any projects in here that are no longer required. 
Note that this folder is NOT included in Paratext's Send/Recv operation, so if you 
have carefully crafted PTXprint settings [in the 'shared' subfolder], you will need 
to back these up yourself."""
        
        readme_path = os.path.join(folder, "ReadMe.txt")
        if os.path.isfile(readme_path):
            return
        try:
            with open(readme_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(readme_text + "\n")
        except OSError:
            pass

    def findWriteable(self):
        for t in self.treedirs:
            if "_PTXprint" in t:
                self._ensure_readme(t)
                return t
        for d in self.treedirs:
            t = os.path.join(d, "_PTXprint")
            try:
                os.makedirs(t, exist_ok=True)
            except OSError:
                continue
            self._ensure_readme(t)
            self.addTreedir(t)
            break
        else:
            return None
        return t

    def addToConfig(self, config, section="projectdirs"):
        config.remove_section(section)
        config.add_section(section)
        for i, d in enumerate(self.treedirs, 1):
            config.set(section, str(i), d)


class Project:
    shareddir = "shared/ptxprint"
    localdir = "local/ptxprint"
    printdir = "local/ptxprint"

    def __init__(self, prjdir, ext=None):
        self.prjid = prjdir.prjid
        self.path = prjdir.path
        self.guid = prjdir.guid
        self.ext = ext
        self.configs = {}
        logger.debug(f"Creating Project({self.prjid}) at {self.path} guid={self.guid}")
        self.findConfigs(self.path)

    def __eq__(self, other):
        return self.prjid == other.prjid \
                and self.guid == other.guid \
                and self.path == other.path

    def __repr__(self):
        return f"{self.prjid}[{self.guid}] {self.path}"

    def __hash__(self):
        return hash(self.guid)

    def findConfigs(self, path):
        if not os.path.exists(os.path.join(path, self.shareddir)) and os.path.exists(os.path.join(path, "shared/PTXprint")):
            self.shareddir = 'shared/PTXprint'
        for a in (self.shareddir, self.localdir):
            cpath = os.path.join(path, a)
            if not os.path.exists(cpath) or not os.path.isdir(cpath):
                continue
            for d in os.listdir(cpath):
                p = os.path.join(cpath, d)
                if not os.path.isdir(p) or not os.path.exists(os.path.join(p, "ptxprint.cfg")):
                    continue
                if d not in self.configs:
                    self.configs[d] = ConfigDir(d, p)

    def srcPath(self, cfgid=None, makepath=False):
        if cfgid is None:
            return os.path.join(self.path, self.shareddir)
        if cfgid and cfgid not in self.configs:
            if makepath:
                return self.createConfigDir(cfgid)
            # Where the config would live, not "": os.path.join("", x) silently means the cwd
            return os.path.join(self.path, self.shareddir, cfgid)
        return self.configs.get(cfgid, NullConfigDir).path

    def printPath(self, cfgid, ext=None, noext=False):
        if cfgid is None:
            return os.path.join(self.path, self.printdir)
        if ext is None:
            ext = self.ext
        res = os.path.join(self.path, self.printdir, cfgid)
        if not noext and ext is not None:
            res = os.path.join(res, ext)
        return res

    def shareConfig(self, cfgid, toshared=True):
        cdir = self.configs.get(cfgid, None)
        if cdir is None:
            return False
        ldir = os.path.join(self.path, self.localdir, cfgid)
        sdir = os.path.join(self.path, self.shareddir, cfgid)
        isshared = os.path.normpath(sdir) == os.path.normpath(cdir.path)     # (cdir is a ConfigDir)
        if isshared == toshared:
            return False
        ddir = sdir if toshared else ldir
        copytree(cdir.path, ddir, symlinks=True, dirs_exist_ok=True)
        self.configs[cfgid] = ConfigDir(cfgid, ddir)
        return True

    def createConfigDir(self, cfgid, shared=True, test=False):
        cdir = self.configs.get(cfgid, None)
        if cdir is not None and os.path.isdir(cdir.path):
            # keep an existing config where it is; a local one must not be moved to shared
            return (cdir.path, False) if test else cdir.path
        ddir = os.path.join(self.path, self.shareddir if shared else self.localdir, cfgid)
        # A folder with no ptxprint.cfg (e.g. what is left of a deleted layout) doesn't make the name taken
        testres = not os.path.exists(os.path.join(ddir, "ptxprint.cfg"))
        os.makedirs(ddir, exist_ok=True)
        self.configs[cfgid] = ConfigDir(cfgid, ddir)
        return (ddir, testres) if test else ddir


