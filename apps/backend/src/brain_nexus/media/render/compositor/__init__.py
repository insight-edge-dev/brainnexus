"""Professional HTML/CSS compositor with Playwright screenshot rendering (Mission 40 corrective, sandbox, pre-T00).

Renders standalone HTML pages to PNG/JPEG at exact pixel dimensions using a headless Chromium browser.
Falls back to Pillow text rendering when Playwright is unavailable.
"""

from brain_nexus.media.render.compositor.renderer import render_html_to_image
from brain_nexus.media.render.compositor.templates import compose_creative

__all__ = ["compose_creative", "render_html_to_image"]
