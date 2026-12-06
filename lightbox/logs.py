from gi.repository import GLib

# Two GTK notices that are harmless and only clutter the terminal: the window
# changed size mid-frame (Vulkan "suboptimal" swapchain), and the compositor
# reported frame timing twice. Everything else is still printed.
HARMLESS_LOGS = ("VK_SUBOPTIMAL_KHR", "Duplicate call to gdk_frame_timings_presented")


def _log_writer(level, fields, *_rest):
    if level & GLib.LogLevelFlags.LEVEL_WARNING:
        text = GLib.log_writer_format_fields(level, fields, False)
        if any(s in text for s in HARMLESS_LOGS):
            return GLib.LogWriterOutput.HANDLED
    return GLib.log_writer_default(level, fields, None)


def install():
    GLib.log_set_writer_func(_log_writer, None)
