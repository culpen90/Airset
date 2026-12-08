"""Package the shared interface into a document with an HTTPS origin for WebKit."""

import base64
import re
import sys
from pathlib import Path

web = Path(sys.argv[1])
page = web / "index.html"


def inline_script(match):
    source = (web / match[1]).read_text()
    return "<script>" + re.sub(r"</script", r"<\\/script", source, flags=re.I) + "</script>"


def inline_style(match):
    css = (web / match[1]).read_text()

    def inline_font(font):
        path = web / font[1]
        encoded = base64.b64encode(path.read_bytes()).decode()
        return f'url(data:font/{path.suffix[1:]};base64,{encoded})'

    css = re.sub(r"url\(['\"]?([.\w/-]+\.woff2?)['\"]?\)", inline_font, css)
    return "<style>" + css + "</style>"


html = re.sub(r'<script src="([.\w/-]+\.js)"></script>', inline_script, page.read_text())
html = re.sub(r'<link rel="stylesheet" href="([.\w/-]+\.css)"\s*/?>', inline_style, html)
page.write_text(html)
