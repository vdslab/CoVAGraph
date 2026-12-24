---
name: view-history
description: Going back to a display the chat showed earlier ("the view before the filter", "the colors from before"). Every reply that drew something is recorded as a numbered version; restoring one brings back its styles, layout coordinates, computed groups and metrics, and network exactly.
triggers: [previous view, earlier view, go back to the view, view history, undo the view, the view before, 前の表示, さっきの表示, 以前の表示, 表示の履歴, 前の状態に, さっきの色, 前の配置, 前の見た目, さっきの見た目]
related_tools: [view_list_versions, view_restore, visualization_reset_style, visualization_set_viewport, visualization_generate]
---

## Restore, Don't Rebuild

A request for an earlier view is a restore, not a re-run.

1. Call `view_list_versions`. Each version names what produced it.
2. Pick the version that matches the user's words ("before the filter" is the latest version without the filter channel; "the colors from before" is the version before the latest colour change). If two fit equally, name both briefly and restore the more recent one; the user can ask for the other.
3. Call `view_restore` with that number. It draws the view; do not call `visualization_generate` after it.
4. Report which version you restored and what it shows, in the user's words. Mention that the step back can itself be undone.

## When Not to Restore

- Clearing one style ("remove the colors") is `visualization_reset_style`, not a restore: the rest of the current view stays.
- Zooming back out is `visualization_set_viewport`; the viewport is never part of a version.
- Restoring also puts back the computed attributes the view shows, so a grouping recomputed since returns to what it was then. Do not recompute it.
