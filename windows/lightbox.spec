# PyInstaller spec for the Windows build. Run by windows/build.sh, which makes
# build/icon/lightbox.ico and lightbox/_build.py first.
# Output: dist/Lightbox/ with Lightbox.exe.

import os

root = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[root],
    datas=[
        (os.path.join(root, "lightbox", "style.css"), "lightbox"),
        # app.py looks for data/icons next to the lightbox package.
        (os.path.join(root, "data", "icons"), os.path.join("data", "icons")),
    ],
    hiddenimports=[
        "gi.repository.Adw", "gi.repository.Gdk", "gi.repository.GdkPixbuf",
        "gi.repository.Gio", "gi.repository.GLib", "gi.repository.Graphene",
        "gi.repository.Gsk", "gi.repository.Gtk", "gi.repository.Pango",
    ],
    hooksconfig={
        "gi": {
            "module-versions": {"Gtk": "4.0", "Gdk": "4.0", "Gsk": "4.0", "GdkPixbuf": "2.0"},
            "icons": ["Adwaita", "hicolor"],
            "themes": ["Adwaita"],
            "languages": ["en_US"],
        },
    },
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Lightbox",
    console=False,
    icon=os.path.join(root, "build", "icon", "lightbox.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="Lightbox")
