# Config templates fitted to the project's writing system

## Context
Most users start from the Default config and hand-tune page size, columns, margins, fonts, sizes and spacing. We want a set of ready-made **templates** (e.g. "Pew Bible A5 2-col", "Large print", "Team check draft") that anyone can pick in the GUI or name on the command line. Applying one must make a config that suits *this* project's language: a font that covers the text, a size that looks like the template's intended size in that script, and line spacing that fits the script's ink.

Decisions so far:
- Templates ship with PTXprint, and organisations can add their own.
- A template only ever **creates a new config**. Changing an existing config stays with Import Settings.
- **Configs and templates share one namespace.** `-c NAME` uses the config NAME if it exists. If it doesn't and a template NAME exists, the config is created from that template and saved. There is no `--template` flag, no `--readonly` mode and no CLI listing.
- **Font:** if Settings.xml has a `DefaultFont`, that is the font, without any check: the project's text is edited in it, so it covers the text, and the person choosing the template has it. Only without one are the fonts in `shared/fonts`, the LDML and the Language Font Finder tried, each checked for coverage.
- **Size and spacing:** set by **measuring the project's own text**, as `dbl2ptx` already does. The result is then scaled by Settings.xml `DefaultFontSize`/12 when that is set.

- The Configuration Wizard is out of scope.

**Key finding:** `dbl2ptx.py` already does "base config + fit to the text", but only for DBL imports.
- `findFont` (`dbl2ptx.py:818`) tries Settings/LDML hints, then the Language Font Finder, and checks coverage.
- `measureText` / `sizeFromMeasurement` / `spacingGap` (`:933-1036`) set size and spacing from the text.
- `digitMapping` (`:464`) chooses digit mapping.
- `applyToConfig` (`:1216`) writes the result.

Templates generalise that pipeline to existing Paratext projects.

## Template format
A template is a folder (or a `.zip` of one) named by its id:
```
<id>/
  template.json        metadata (below)
  ptxprint.cfg         layout settings; no project id, books, titles or fonts that matter
  ptxprint.sty / ptxprint-mods.sty / ptxprint-mods.tex / FRTlocal.sfm / changes.txt   (optional)
  preview.png          (optional, for the GUI)
```
`template.json`:
```json
{ "name": "Pew Bible, A5, two columns", "description": "...", "category": "Full Bible",
  "textsize": 9.0,          // body size as Charis-SIL-equivalent points (dbl2ptx --textsize meaning)
  "spacing": "normal",      // tight|normal|loose, or "gap": 0.42 (em)
  "keep": ["s_fontsize"] }  // optional: widgets the fitting must not touch
```
Rules for template content:
- It never carries piclists, AdjLists, picChecks or override files. The same filter as dbl2ptx's `_skipcfgfiles` applies.
- It carries no project vars (title, language name), so nothing leaks into a project.
- Style font sizes are relative to the body size (`paper/fontfactor`), so they scale automatically.

## Where templates are found (user overrides shipped for the same id)
1. **Shipped:** `resources/templates/<id>/`, found through `getResourcesDir()` (`utils.py:842`).
   - Add a `getfiles('resources', ...)` line for it to `ptxprint.spec` (beside `:390`/`:404`).
   - Check that the Linux `/usr/share/ptx2pdf/resources` install picks it up.
2. **User:** `appdirs.user_data_dir("ptxprint","SIL")/templates/<id>/`. Installed add-ons write here.

**Organisation templates are add-on zips**, so there is no special folder or setting.
- An add-on is a `.zip` with a top-level `templates/` folder (one `<id>/` per template). Later it could also carry other user-data folders.
- **Installing:** `installAddon(zipfile)` in `configtemplates.py` expands the add-on into the user data dir.
  - It accepts only known top-level folders (`templates/`) and refuses absolute paths or `..`.
  - It replaces any same-id template already installed.
  - It returns the ids it installed.
- **Where to install from:**
  - CLI: `--addon FILE.zip` (repeatable), which runs before anything else.
  - GUI: an "Add Templates…" file button in the New Config dialog (below).
- **Precedence:** a user template with the same id as a shipped one replaces it, so a house style wins.

## Text-fitting pipeline (new module `python/lib/ptxprint/fontfit.py`)
It fits the font, size and spacing to the project's writing system. The name avoids "localise", which suggests UI translation. Move the generic pieces out of `dbl2ptx.py` into `fontfit.py`, and have dbl2ptx import them with no behaviour change:
- `TextStats`, `analyseText`, `findFont`, `FontFinder`, `fontCoverage`, `measureText`, `sizeFromMeasurement`, `spacingGap`, `digitMapping`
- the LDML/Settings part of `_fillFromSettings`

Then add:
- `projectInfo(view)`: builds the `ProjectInfo` (langtag, script, direction, font hints and features) from `view.ptsettings` and its LDML.
- `fitSettings(info, stats, tmeta, nointernet)`: returns a widget→value dict:
  - `fcb_script`, `fcb_textDirection`, `c_RTL*`
  - `bl_fontR` (with features and digit mapping), followed by `onFontChanged` for B/I/BI
  - `s_fontsize`, `s_linespacing`, `c_lockFontSize2Baseline=False`
  - It leaves out any widget listed in `keep`.
- **Font order:** `projectInfo` puts Settings.xml `DefaultFont` (raw, before the LDML override in `ptsettings.py`) first in `info.fonthints`. `findFont(..., preferred=("Settings.xml",))` takes it as it is: no coverage check, and if it isn't installed here the template's size and spacing are kept.
- **Paratext size ratio:** when Settings.xml has `DefaultFontSize`, multiply the measured size and line spacing by `DefaultFontSize/12`.
  - It is applied after measurement, so the gap stays in proportion.
  - The report notes it.
  - **To check in testing:** projects that already enlarge a small-looking script in Paratext may come out too big, because measurement already corrects for that. If so, cap the ratio or drop it.
- **Style fonts:** check each `FontName` in the template's sty files against the text with `fontCoverage`. Drop any that lack coverage, so that style falls back to the body font. The report says which were dropped.
- **No text yet** (a new project): the size is the template's `textsize`, and the lines are set solid: line spacing = (hhea ascent + descent) / upem × size. The Paratext size ratio still applies.
- **`-N`/no internet:** skip the Language Font Finder and use local and hint fonts only.
- **Downloaded fonts** go to `<prj>/shared/fonts`, as in dbl2ptx.
- **Report:** return the `info.report` notes (font, source, size, spacing reasoning). They go to the log and to the GUI result message.

## Creating the config (`view.py`)
Add `ViewModel.createConfigFromTemplate(tid, cfgname=None, nointernet=False)`. Steps:
1. Refuse if `cfgname` already has a `ptxprint.cfg`.
2. `Template.copyTo(project.createConfigDir(cfgname))` (in `configtemplates.py`) copies the template's files and adds the `[config]`/`[project]` sections.
3. Fix project id, config name and paths with `_adaptCopiedConfig` (`view.py:705`).
4. `setConfigId(cfgname)`.
5. Apply `fitSettings`, then any `-D` defines.
6. `saveConfig(force=True)` when `save` is set.

The template lookup lives in a small `TemplateList` class in a new `configtemplates.py`: `find(id)`, `list()`, and `.meta`/`.path` per template.

## Command line (`main.py`)
- `-c NAME`, where NAME is not a config in the project (today that only warns, `main.py:638-640`):
  - If `TemplateList().find(NAME)` succeeds, call `createConfigFromTemplate(NAME, NAME)` before `setConfigId` (`main.py:647-652`). Then carry on as normal, so `-P` prints the new config.
  - Otherwise, keep today's warning.
- **An existing config always wins.** A config made from a template is just a config from then on, and a later template change does not touch it.
- **GUI startup:** do the same when the user config names a config that is missing but matches a template.
- **`-D`** overrides apply after fitting, so a user can still force `s_fontsize`.
- **`--addon FILE.zip`** (repeatable) installs add-ons before the above.

## GUI
- **Rename the button:** `b_saveAsNewConfig` becomes "New Configuration…" (tooltip and label; the widget id stays).
- **Its dialog** `dlg_configName` (`onSaveAsNewConfig`, `gtkview.py:4661`) gains a "Start from" list above the name field:
  - The first row is "A copy of the current configuration (<name>)". It is selected by default and behaves as today.
  - Then one row per template, by name only.
  - Beside the list, the chosen row's description, and below it its `preview.png` (up to 300 px), both changing as the selection moves.
  - The config name follows the chosen template's id until the user types a name of their own.
  - Previews are 300 px high, taken from a page of a real print that has both prose and poetry.
  - An "Add Templates…" button picks an add-on zip, runs `installAddon` and refreshes the list.
- **On OK with a template chosen:** run `createConfigFromTemplate` in place of the copy path, switch to the new config, and show the fitting report.
  - "Replace it if it already exists" still works: it deletes the old config, then builds it fresh from the template.
- The button shows at every UI level, so the whole dialog (including the template list) is in `_ui_minimal`.
- No "Save as Template": templates are made by hand, by cutting a real config down to its layout keys.

## Shipped starter set
Start with 4–6 templates, each cut down from a real config:
- Pew Bible A5 2-col (`pewA5`)
- Pew Bible A5 booklet (`pewA5Booklet`): `pewA5` printed 2-up on A4. Its preview is one landscape sheet: a book's last page on the left, a full page on the right
- Mobile phone (`mobile`), from BSB_1's mobile config: 70×140 mm, one column, `\add` in a slanted (faux italic) body font
- NT portion A5 1-col
- Large print
- Team-check draft (wide margins, single column, hide empty verses)
- Diglot A4

## Phasing
1. Move the pipeline to `fontfit.py` (dbl2ptx tests must still pass). Add `TemplateList`, `createConfigFromTemplate`, `-c` creating from a template, `--addon`/`installAddon`, and one shipped template.
2. Settings.xml font used as is, the no-text fallback (set solid), the dialog at Minimal UI level, `Template.copyTo`, the mobile template. Later: the style-font coverage check.
3. The rest of the starter set.

## Critical files
- `python/lib/ptxprint/dbl2ptx.py`: source of the moved functions
- new `python/lib/ptxprint/fontfit.py` and `python/lib/ptxprint/configtemplates.py` (`TemplateList`, `Template.copyTo`, `installAddon`)
- new `resources/templates/`
- `python/lib/ptxprint/view.py`: `createConfigFromTemplate`, reusing `_adaptCopiedConfig`, `createConfigDir`, `onFontChanged` and `saveConfig`
- `python/lib/ptxprint/main.py`: `--addon` and the template fallback before `setConfigId`
- `python/lib/ptxprint/gtkview.py` and `ptxprint.glade`: the button rename, and the `dlg_configName` template list
- `ptxprint.spec`: packaging of `resources/templates`

## Verification
- **Unit tests** (`test/`):
  - `TemplateList` precedence (user overrides shipped); `installAddon` (expands `templates/`, rejects `..`, absolute paths and unknown folders, replaces the same id)
  - `fitSettings` on a Latin project (WSGlatin) and on a non-Latin project from `projects/`. Check script and direction, a font that covers the text, and that the size and spacing differ sensibly from the Latin case.
  - The existing dbl2ptx tests still pass after the move.
- **Headless:**
  - `taskset -c 0-7 nice -n 10 ptxprint -p projects/ PRJ -c pewA5 -P`, on a project without that config. Then check the new `shared/ptxprint/pewA5/ptxprint.cfg` (font from Settings.xml, fontfactor, linespacing) and the PDF.
  - Run it again: the existing config is used unchanged.
  - The same with `-N`: no network.
  - A Settings.xml font that lacks coverage falls through to the LDML or LFF.
  - `--addon` with a test zip, including one containing `../x`, which is refused.
- **GUI:** a broadway replay test for New from Template.
- **Delivery:** as patch files in `patches/`, nothing committed.
