## What this tab is for

The **Basic** tab is the first tab in PTXprint. You come here to:

* choose the **project** (the Paratext project with the Scripture text),
* choose, make, lock, copy or delete a **layout** (a named set of settings),
* choose **what to print** – one book, part of a book, several books, or a module,
* check the **copyright and license** statement for the publication.

Start here every time. Most other settings depend on the project and layout that you choose here.

## Project

Choose your Paratext project in the **Project** list. PTXprint shows the full name of the project next to the list.

* When you change to another project, PTXprint first saves the current layout. Then it opens the layout that you last used with the new project (or **Default**).
* The last item in the **Project** list is a blue **Import...** item. It opens the **Import Scripture...** dialog. Use it when you have a Scripture text bundle (a .zip file) but not a Paratext project, or to install the sample text (the Berean Standard Bible).

### Copyright & Licensing

(Regular and Full views.) Click **Copyright & Licensing** to open the area. It has two parts:

* **Copyright** – the copyright statement. PTXprint fills it in from the Paratext project settings. You can change it here. Click **Reload copyright from Paratext project** to get the Paratext text back.
* **License** – choose one of the Creative Commons licenses, **All Rights Reserved**, or type your own license.

PTXprint puts these texts into the front matter (for example on the back of the title page) through the variables `\zcopyright` and `\zlicense`. Special codes work in both boxes: `(c)` becomes ©, `(r)` becomes ®, `(tm)` becomes ™, `~` is a non-breaking space, and `//` forces a new line.

## Layout

A **layout** (called a configuration in older versions of PTXprint) is a named set of settings. One project can have many layouts, for example one for a draft and one for the final book. Do not confuse a layout with the **Layout** tab, which holds the page size, margins and columns of the current layout. See the chapter about the main window for more about layouts and saving.

* **Name** – the list of saved layouts. Choose one to load its settings. Or type a new name here and click **Save** to make a new layout. Use only the letters a–z and A–Z, numbers, brackets `( )`, underscores `_` and hyphens `-`. No spaces.
* **New Layout...** opens the **New Layout** dialog. A new layout can be a copy of the current one, or start from a template.
* The **lock** button locks or unlocks the layout with a password.
* The **Copy layout to other projects** button opens the **Copy Layout To...** dialog. (Regular and Full views.) It is greyed out for the **Default** layout, because **Default** is never copied to other projects.
* **Delete** removes the selected layout. For the **Default** layout, this button is replaced by **Reset**.
* **Import Settings...** opens the **Import Settings** dialog, to bring in settings from a PDF, a ZIP archive, or another layout. See the chapter "Importing settings". (Basic, Regular and Full views.)
* **Run Tutorial...** steps through a tutorial file on the current project and layout. See "Run a tutorial" below. (Basic, Regular and Full views.)
* **Notes** – an optional description of the layout, for you and your team. (Basic, Regular and Full views.)

When you choose another layout in the **Name** list, PTXprint does **not** save the current one. Click **Save** first.

## What to Print

Choose one of three ways to say what goes into the PDF:

* **Single Book** – choose one book in the list. To print only part of the book, type chapter numbers in **From Chapter** and **To**. When you choose a new book, PTXprint sets the chapters to the whole book.
* **Portions or Multiple Books** – click **Select Multiple Books...** to choose books by clicking them, or type a list in the box. You can type book codes (`MAT MRK LUK JHN`), book ranges (`MAT-REV`) and references (`JHN 2:1-12`, `PSA 23; 100; 117`, `GEN 1:1-2:3`). Use the 3-letter USFM codes (for example `JHN`, not `John`). Press **Ctrl+B** to jump to this box.
* **Module** – print a module file. It can be a Paratext module (a .sfm file that lists passages to include), or a Markdown file (.md, a plain-text document with simple formatting marks), which PTXprint will try to typeset as it is. Click **Choose...** to select the file. Click **Edit...** to see it on the **View+Edit** tab. (Module: Basic, Regular and Full views; **Edit...**: Regular and Full.)

If you type in **From Chapter** or **To**, PTXprint changes to **Single Book**. If you type in the book list, PTXprint changes to **Portions or Multiple Books**.

The FRT (front matter) book is not in the book lists. Set up the front matter on the **Peripherals** tab instead.

## Dialogs on this tab

### New Layout

Opens when you click **New Layout...**. It has three parts:

* **Start from:** – what the new layout starts from. The first item, **A copy of the current layout**, copies the current settings. The other items are **templates**: ready-made layouts that come with PTXprint, for example **Mobile phone**, **Pew Bible, A5, two columns**, **Pew Bible, A5 booklet on A4** and **Draft, A4, double-spaced**. Click an item to see its description and a picture of a page.
* **Layout Name:** – the name of the new layout. When you choose a template, PTXprint fills in a short name for it (for example `pewA5`) until you type your own. **OK** stays greyed out until the name is valid. A message below the box says if the name has spaces or special characters, or if a layout with that name already exists.
* **Add Templates...** – adds templates from an add-on file (see the control notes).

Click **OK**. While PTXprint makes the layout, the **New Layout...** button stays green and the status line says what it is doing. Then PTXprint saves the new layout and changes to it.

* **A copy of the current layout:** the new layout gets the current settings, including changes that are not saved yet.
* **A template:** PTXprint fits the template to your project. It chooses a font that covers the text of the project (the font set in Paratext comes first), and sets the font size and line spacing from the project's own text, so that the page looks as the template intends in your script. A message then tells you which font, size and line spacing it chose, and why. Check them on the **Fonts+Script** and **Layout** tabs.

If the name already exists, you can tick **Replace it if it already exists**. Then PTXprint deletes the old layout and makes the new one in its place. The **Default** layout can never be replaced. The box is unticked each time the dialog opens, so you must choose to replace each time.

Tip: Click **Save** before **New Layout...**, so that the current layout also keeps your latest settings.

### Lock/Unlock Layout

Opens when you click the **lock** button. Locking protects a layout so that nobody changes or deletes it by mistake.

* **To lock:** type a password (up to 16 characters) and click **OK**. PTXprint saves the layout and then locks it. The lock icon changes, and dots appear in the box next to the name.
* **To unlock:** click the lock button again, type the same password, and click **OK**. If the password is wrong, the layout stays locked and the status line says "Incorrect password".
* You must type a password to lock. If the box is empty, PTXprint does not lock the layout and asks you for a password.
* **Cancel** (or closing the dialog) never locks or unlocks anything.
* While a layout is locked, **Save**, **Delete** and **Notes** are greyed out, and PTXprint does not save changes (not even when you print). You can still try out settings and print, but the changes are not kept.
* You cannot lock the **Default** layout.

### Copy Layout To...

Opens when you click the **Copy layout to other projects** button. Use it when several projects need the same layout (for example, a series of New Testaments in related languages).

1. Click the projects that should receive a copy of the current layout. The current project is shown in black and cannot be chosen. The **Recent** list at the bottom shows your selection, and remembers your last 10 selections.
2. Choose what to do if a target project already has a layout with the same name:
   * **Do NOT Replace Existing Layout** – skip those projects. Use this the first time you copy.
   * **Merge Layouts From Both** – combine the two. Settings that were changed in the target project since the first copy are kept.
   * **Overwrite With Recent Changes** – settings that were changed in this (source) project replace the target settings.
3. Leave **Keep each project's own language-specific variables** ticked (the normal choice), so that each target project keeps its own titles and language name. Untick it only if the target projects should get the same values as this project.
4. Click **OK**.

The **Default** layout is never copied, and the button is greyed out while **Default** is selected. Use **New Layout...** to give the layout a name first.

PTXprint copies the saved files of the layout: the settings, the styles, the changes and TeX files, and the front matter. Adjust lists (paragraph adjustments) are not copied, because they belong to one text. Click **Save** before you copy, so that the copy has your latest settings.

### Select Books To Export to PDF

Opens when you click **Select Multiple Books...**. Each book in the project is a button. Click a button to select or unselect that book. Hold **Shift** and click another book to select or unselect all books between the two. The buttons at the side select groups: **All Books**, **Old Testament**, **New Testament**, **Deuterocanon**, **Extra Material**, **Toggle Books** (reverse the selection), and **Reset All** (unselect all). A group button selects all books of that group. If they are all selected already, it unselects them. Click **OK**. PTXprint puts the books in the book list in normal Bible order. You can then change the order by typing in the list.

### Import Scripture...

Opens when you choose **Import...** at the end of the **Project** list. There are two ways to get a text:

* **Install BSB** – installs the Berean Standard Bible that comes with PTXprint. It is good for practice and as a second text in a diglot.
* **Step 1 – Step 3** – install a Scripture text bundle (.zip):
  1. Download a bundle from the **Primary DBL site** (Digital Bible Library – you must log in) or the **Open.Bible site**. Choose a bundle that has the text (not only audio). The USX format is best.
  2. Click **Locate...** and choose the .zip file.
  3. Check the project name in **Assign a Name for the Project** and click **OK**.

PTXprint creates the new project in a folder called `_PTXprint` inside your Paratext projects folder, and opens it.

### Please Confirm...

PTXprint asks you to confirm before something that cannot be undone:

* **"You are about to REMOVE the '...' layout"** – appears when you click **Delete**. It names the layout. Click **Yes** to delete it, or **No** to keep it. Its settings and working files are deleted. PDF files that you made from it are **not** deleted.
* **"You are about to CREATE a diglot (or polyglot) layout"** – appears when you turn on a diglot. PTXprint suggests that you first use **New Layout...** to make a new layout for the diglot.

## Common tasks

### Start a new publication from an existing layout

1. In **Project**, choose the project.
2. In **Name**, choose the layout that is closest to what you want.
3. Click **Save** (so that the latest settings are on disk).
4. Click **New Layout...**. Leave **A copy of the current layout** selected, type a new name (for example `NT_A5`) and click **OK**.
5. Now change the settings. The old layout stays as it was.

### Start a new publication from a template

1. In **Project**, choose the project.
2. Click **New Layout...**.
3. In **Start from:**, click a template, for example **Pew Bible, A5, two columns**. Read the description and look at the picture.
4. Keep the suggested name, or type your own, and click **OK**.
5. Wait until the **New Layout...** button is no longer green. Read the message about the font, size and line spacing, and click **OK**.
6. Print a book, and change any settings you want.

### Print one book, or part of a book

1. Click **Single Book** and choose the book in the list.
2. To print only some chapters, type the first chapter in **From Chapter** and the last chapter in **To**.
3. Click **Print (Make PDF)**.

### Print several books, or selected passages

1. Click **Select Multiple Books...**, click the books you want (or click **New Testament**), then click **OK**.
2. Or type in the book list, for example `MAT-ACT` or `PSA 23; 100; 117 LUK 15:11-32`.
3. Click **Print (Make PDF)**.

### Protect a finished layout

1. Choose the layout in **Name** (not **Default**).
2. Click the **lock** button.
3. Type a password and click **OK**. Remember the password.

### Use the same layout for another project

1. Click **Save**.
2. Click the **Copy layout to other projects** button. (Regular or Full view. The layout must not be **Default**.)
3. Click the target project(s).
4. Choose **Do NOT Replace Existing Layout**, leave **Keep each project's own language-specific variables** ticked, and click **OK**.
5. In **Project**, choose the target project and check the copied layout.

### Set or correct the copyright statement

1. Change to the **Regular** or **Full** view if needed.
2. Click **Copyright & Licensing** to open it.
3. Type the copyright text (type `(c)` for ©), or click **Reload copyright from Paratext project**.
4. Choose or type the **License**.

### Get a text to practise with

1. Open the **Project** list and choose **Import...** (the last item).
2. Click **Install BSB**. PTXprint installs and opens the BSB project.

### Delete a layout that you do not need

1. Choose it in **Name**.
2. Click **Delete**. Check that the message names the right layout, then click **Yes**.
3. PTXprint changes to the **Default** layout and deletes the settings and working files of the old one. The PDF files that you made from it stay in the output folder.

### Run a tutorial

A tutorial is a file with a list of steps (a .json file, or a recorded test in a .zip file). You may get one from a trainer.

1. Choose the project and layout to practise on. The tutorial makes its changes there, so use a practice layout (for example make one with **New Layout...**).
2. Click **Run Tutorial...** and choose the tutorial file.
3. A small tutorial window opens. It shows the next step, and PTXprint highlights the control that the step uses.
4. Click **Step** (or press **Space**) to do the next step, **Skip** (or **S**) to leave it out, or **Play** (or **P**) to do the steps one after another. **Run to end** does all the remaining steps.
5. Close the tutorial window to stop. If the tutorial needed a higher view level, PTXprint changes the view level while it runs and changes it back when you close the window.

## Common problems

### My recent changes were lost when I chose another layout

**Cause:** Choosing another layout in the **Name** list does not save the current one. **What to do:** Always click **Save** before you change layouts.

### The lock button is greyed out

**Cause:** The **Default** layout cannot be locked. **What to do:** Use **New Layout...** to make a named layout, then lock that one.

### I cannot save, and Delete and Notes are greyed out

**Cause:** The layout is locked. **What to do:** Click the lock button and enter the password, or use **New Layout...** to make a new, unlocked copy.

### There is a Reset button instead of Delete

**Cause:** The **Default** layout is selected. It cannot be deleted, so **Reset** is shown instead. Be careful: **Reset** asks no question. It at once sets all settings of the Default layout back to the PTXprint defaults, and deletes the files in the Default layout folder. Other layouts are not changed.

### The OK button in "New Layout" is greyed out

**Cause:** The name is empty, has spaces or special characters, or is already used. **What to do:** Read the message below the box. Use only letters a–z and A–Z, numbers, `(`, `)`, `_` and `-`.

### Nothing seems to happen after I click OK in "New Layout"

**Cause:** Making a layout from a template takes some time, because PTXprint measures the project's text. **What to do:** Wait while the **New Layout...** button is green. A message appears when the layout is ready.

### PTXprint says "Unknown book code"

**Cause:** The book list has a word that is not a 3-letter USFM book code (for example `John`). **What to do:** Use the codes, for example `JHN`, `MAT`, `1CO`.

### I cannot find the FRT book in the list

**Cause:** PTXprint does not list FRT as a book. **What to do:** Set up front matter on the **Peripherals** tab.

### The Primary DBL site and Open.Bible site links do not work

**Cause:** **Disable ALL Internet Use** is ticked on the **Advanced** tab. **What to do:** Untick it, or download the bundle another way and use **Locate...**.

### Copyright & Licensing or Copy layout are missing, or Reset is greyed out

**Cause:** They are only available in the **Regular** and **Full** views. **What to do:** Click **≡** › **View Level** › **Regular View**.

### The Copy layout to other projects button is greyed out

**Cause:** The **Default** layout is selected. PTXprint never copies **Default** to other projects. **What to do:** Use **New Layout...** to save the settings under another name, then copy that layout.

## Control notes

### @btn_dbl_ok
Installs the bundle chosen with **Locate...**, using the name in **Assign a Name for the Project**, and opens the new project. Greyed out until the name is valid and not already used.

### @btn_dbl_cancel
Closes the dialog without installing anything. PTXprint goes back to the project that was open before.

### @btn_locateDBLbundle
Opens a file chooser in the `Bundles` folder of your Paratext projects folder. PTXprint then shows the file name and suggests a project name from the bundle (adding a number if that name is already used). Shortcut: **Alt+O**.

### @t_DBLprojName
PTXprint suggests a name from the bundle. Use no spaces or special characters. A message appears below the box if the name cannot be used.

### @lb_DBLdownloads
Opens the Digital Bible Library website in your browser.

### @lb_openBible
Opens the Open.Bible website in your browser. Its bundles are openly licensed.

### @tv_cfgTemplates
**A copy of the current layout** is selected when the dialog opens. A template gives a new layout a ready-made page design (paper size, columns, margins, headers and notes). PTXprint then fits the font, font size and line spacing to this project's text. The description and picture beside the list change as you click.

### @btn_addTemplates
Adds templates from an add-on: a .zip file of templates that your organization or a trainer gives you. PTXprint installs them for you on this computer, adds them to the **Start from:** list and selects the first new one. A template with the same name as one you already have replaces it. If the file holds no templates, PTXprint says so and installs nothing.

### @btn_cfg_ok
Creates the new layout, saves it, and changes to it. Greyed out until the name is valid.

### @btn_cfg_cancel
Closes the dialog. No new layout is made.

### @t_configName
Use a short, clear name such as `NT_A5` or `Draft_2col`. Letters with accents are not allowed. The message below the box says if the name is not valid or already exists. Write longer descriptions in **Notes** on the Basic tab.

### @btn_mbs_ok
Puts the selected books in the book list, in normal Bible order. PTXprint changes to **Portions or Multiple Books** if any books are selected.

### @btn_mbs_cancel
Closes the book selector without changing the book list.

### @btn_mps_ok
Copies the current layout to all selected projects, using the option you chose. The copy uses the saved files, so click **Save** in the main window before you open this dialog.

### @btn_mps_cancel
Closes the dialog. Nothing is copied.

### @ecb_mpsTargets
You can also type project names here, separated by spaces. PTXprint remembers your last 10 selections, which helps when you copy to the same group of projects again and again.

### @r_copyConfig_noReplace
Projects that already have a layout with this name are left unchanged. The safest choice.

### @r_copyConfig_merge
Settings not changed in the target are updated from this project.

### @r_copyConfig_overwrite
Use it when this project is the "master" layout for a group of projects.

### @btn_pw_ok
Locks the layout with the password you typed, or unlocks it if the password matches. If the layout is not locked and the box is empty, nothing is locked and PTXprint asks for a password. If the password is wrong, the layout stays locked and the status line says so.

### @btn_pw_cancel
Closes the dialog. Nothing is locked or unlocked, and the password box is cleared.

### @t_password
PTXprint stores only a coded form of the password. If you forget it, you cannot unlock the layout in PTXprint, so keep it somewhere safe.

### @fcb_project
When you change the project, PTXprint saves the current layout first and opens the last layout you used with the new project. The last item, **Import...** (in blue), opens the **Import Scripture...** dialog.

### @ecb_licenseText
Used in the front matter through `\zlicense`. Ask your organization which license to use.

### @textv_copyright
PTXprint fills it from the Paratext project settings when it is empty. `(c)`, `(r)` and `(tm)` change to ©, ® or ™ as you type. Used in the front matter through `\zcopyright`.

### @btn_resetCopyright
If Paratext has no copyright statement, PTXprint shows a message in the status line.

### @t_configNotes
For example "A5 NT for village distribution, 2 columns". Saved with the layout, so other team members see it after Send/Receive. Greyed out when the layout is locked.

### @t_invisiblePassword
Empty when the layout is not locked. You cannot type here; use the lock button.

### @btn_lockunlock
Opens the **Lock/Unlock Layout** dialog. The icon shows whether the layout is locked.

### @btn_copyToTargetProj
Opens the **Copy Layout To...** dialog. Greyed out when **Default** is selected (hold the mouse over the button to see why).

### @ecb_savedConfig
Choose a layout to load its settings. Click **Save** first.

### @t_savedConfig
The text part of the layout **Name** box. Type a new name and click **Save** to create a new layout from the current settings. Characters that are not allowed (such as spaces) are removed.

### @btn_deleteConfig
Deletes the selected layout after you click **Yes** in the **Please Confirm...** dialog. The dialog names the layout, so check the name. PTXprint first changes to the **Default** layout, then deletes the settings and working files of the old one. Other layouts are not touched. This cannot be undone. If some files cannot be deleted (for example because they are open in another program), the status line lists them. For the **Default** layout you see **Reset** instead. Greyed out when the layout is locked, and in the **Mini** view.

### @btn_resetDefaults
Only shown when the **Default** layout is selected. PDF files are kept. The status line confirms when the reset is done. Use it only when you really want to start again. Greyed out in the **Mini** and **Basic** views.

### @btn_importSettings
In the dialog you also choose which groups of settings to bring in. See the chapter "Importing settings".

### @ecb_book
Used when **Single Book** is selected. When you choose a book, PTXprint sets **From Chapter** to 1 and **To** to the last chapter of that book, and changes to **Single Book**.

### @btn_chooseBooks
Opens the **Select Books To Export to PDF** dialog. Shortcut: **Alt+O**.

### @r_book_module
A Paratext module file is usually in the project's `Modules` folder. Choose the file with **Choose...**.

### @r_book_multiple
Use it for several books, a range such as `MAT-REV`, or selected passages such as `PSA 23; 100`. PTXprint changes to this option when you type in the book list or pick books with **Select Multiple Books...**.

### @r_book_single
Use **From Chapter** and **To** for a range of chapters.

### @ecb_booklist
Separate items with spaces. Books print in the order you type. The drop-down remembers your recent lists.

### @t_chapfrom
Only numbers are allowed. If you type a number below 1 or above the last chapter, PTXprint corrects it. Typing here selects **Single Book**.

### @t_chapto
PTXprint corrects numbers that are too high or lower than **From Chapter**. Typing here selects **Single Book**.

### @btn_chooseBibleModule
Opens a file chooser (in the project's `Modules` folder) to select the module file. Choose **Modules** in the file type list for .sfm modules, or **Markdown** for .md files. The file name is then shown next to the button and **Module** is selected. If you cancel, PTXprint changes back to **Single Book**. Shortcut: **Alt+O**.

### @btn_editModule
Only works after you have chosen a module. You can look at the module there or change it.

### @b_saveAsNewConfig
Opens the **New Layout** dialog. A copy of the current layout includes unsaved changes. Use it to start a new publication from an existing one or from a template, or to make an unlocked copy of a locked layout. The button stays green while the new layout is being made.

### @c_overwriteConfig
Leave it unticked in normal use; then PTXprint does not accept a name that already exists. When ticked, the old layout is deleted when you click **OK**, and this cannot be undone. If you type the name of the layout that you are in, PTXprint makes it again: from the template if one is chosen, or else from the layout it was first copied from (if PTXprint knows it), or else it just saves it.

### @c_copyConfig_skipVars
The variables are listed on the **Peripherals** tab. After the copy, fill them in on each target project that did not have this layout before.

### @b_installBSB
Installs the BSB as a project called `BSB` in your projects folder, opens it and closes the dialog. No internet is needed. Use it to practise, to try out settings, or as the second text in a diglot.

### @btn_runTutorial
Opens a file chooser for the tutorial file, then a small tutorial window. The steps really change the settings, so use a practice layout. See "Run a tutorial" in this chapter.

### @b_mbsAll
If all books are already selected, it unselects them all.

### @b_mbsOT
If they are all selected already, it unselects them. Other books are not changed.

### @b_mbsNT
If they are all selected already, it unselects them. Other books are not changed.

### @b_mbsDC
If they are all selected already, it unselects them. Other books are not changed.

### @b_mbsXtra
Extra books are for example the glossary (GLO), the indexes (TDX, NDX) and XXA–XXG. If they are all selected already, it unselects them. Other books are not changed.

### @b_mbsToggle
For example, click **New Testament** and then **Toggle Books** to select everything except the New Testament.

### @b_mbsNone
Use it to start your selection again.
