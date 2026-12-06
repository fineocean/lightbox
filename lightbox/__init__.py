"""Lightbox: a folder-based photo and video viewer for GNOME (GTK 4 + libadwaita).

Layout of the package:
  constants.py   sizes, paths, supported formats
  logs.py        hides two harmless GTK terminal notices
  util.py        small helpers (natural sort, paths, LRU cache)
  media.py       finding, measuring and decoding photos and videos
  layout.py      row math for the mosaic and the grid
  config.py      settings load/save
  keys.py        keyboard shortcuts and their defaults
  style.css      all styling
  widgets/       the building blocks (tiles, mosaic rows, feed items, zoom view,
                 sidebar rows, folder strips, pinned heading, mosaic style switch)
  window/        the main window, one part per area of the app
  app.py         the Adw.Application and main()
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
