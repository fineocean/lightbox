"""The main window, assembled from one part per area of the app:

  main.py     building the window (sidebar, stage, strip, mosaic, feed) and
              placing the buttons that float over the headers
  chrome.py   fullscreen (hiding headers / strip) and keyboard shortcuts
  folders.py  roots, the sidebar folder list, pin / exclude / cover menus
  folder_order.py  folder order: drag to reorder in the sidebar
  overview.py the folder view (the sidebar widened to the whole window)
  views.py    opening a folder and switching single / mosaic / feed
  photo.py    single view: the strip under the center frame, video, GIF/WebP
  mosaic.py   measuring photo shapes and laying out justified rows
  sorting.py  sorting by name or date (day / month / year sections)
  feed.py     the vertical feed, its zoom and sharp slice loading
  places.py   where you were in each folder and view, kept across restarts
  thumbs.py   thumbnail loading and binding to tiles
  favorites.py  favorites: the heart, and the Favorites folder
  menus.py    right-click menus, and which menus are open
  dialogs.py  Settings, Keyboard Shortcuts and About
"""

from .main import LightboxWindow

__all__ = ["LightboxWindow"]
