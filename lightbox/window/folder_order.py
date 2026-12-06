"""Custom folder order: drag a folder up or down in the sidebar to move it
(the dragging itself is widgets/folder_list.py). Pinned folders are arranged
among themselves, the rest among themselves. Orders are saved per root;
folders added later follow in name order."""

from gi.repository import GLib

from ..config import save_config


class FolderOrderMixin:
    def folders_reordered(self, _rows):
        shown = [r.path for grid in (self.pinned_grid, self.folder_grid) for r in grid.rows()]
        if not shown:
            return                        # nothing to order (rows are being rebuilt)
        earlier = self.config["folder_orders"].get(self.root, [])
        # Folders not shown now (excluded, or on a drive that isn't there) keep their
        # place: each stays right after the folder it followed before.
        visible = set(shown)
        order = list(shown)
        after = None                      # the shown folder the hidden ones follow
        hidden_run = []
        for p in earlier:
            if p in visible:
                if hidden_run:
                    at = order.index(after) + 1 if after is not None else 0
                    order[at:at] = hidden_run
                    hidden_run = []
                after = p
            else:
                hidden_run.append(p)
        if hidden_run:
            at = order.index(after) + 1 if after is not None else 0
            order[at:at] = hidden_run
        self.config["folder_orders"][self.root] = order
        save_config(self.config)
        self.render_overview()                # the folder view follows (overview.py)

    def reset_folder_order(self):
        if self.root in self.config["folder_orders"]:
            del self.config["folder_orders"][self.root]
            save_config(self.config)
            GLib.idle_add(self.render_folders)
