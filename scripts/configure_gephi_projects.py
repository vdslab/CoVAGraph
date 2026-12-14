"""Set the Gephi project files' display to match the app's first view (ADR 0070).

The GEXF files carry node positions, colours and sizes, but how edges are drawn
is a Gephi display setting kept in the project's visualisation model, not in
the graph. Each `.gephi` file is saved once from Gephi after opening its GEXF;
this script then writes the same settings into all of them:

- edges take their own colour (Self), which the GEXF set to the app's
  edge colour blended onto the canvas background;
- edge thickness is scaled down to look like the app's 1.8 px lines;
- the background is the app's canvas colour, rgb(247, 247, 248);
- the project's author field is left empty.

Usage: python3 scripts/configure_gephi_projects.py evaluation/gephi/*.gephi
"""

import re
import sys
import zipfile
from pathlib import Path

SETTINGS = {
    "edgeColorMode": "SELF",
    # Set by eye in Gephi 0.11.4 against the app's drawing of the info-sci set.
    "edgeScale": "0.45",
    "backgroundcolor": "f7f7f8ff",
}


def _configure(text: str) -> str:
    for key, value in SETTINGS.items():
        text, count = re.subn(
            rf'<{key} value="[^"]*"/>', f'<{key} value="{value}"/>', text
        )
        if count != 1:
            raise SystemExit(f"{key}: expected one setting, found {count}")
    return text


def main(paths: list[str]) -> None:
    for name in paths:
        path = Path(name)
        with zipfile.ZipFile(path) as source:
            entries = [(info, source.read(info)) for info in source.infolist()]
        tmp = path.with_suffix(".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as target:
            for info, data in entries:
                if info.filename.endswith("_vizmodel_xml"):
                    data = _configure(data.decode("utf-8")).encode("utf-8")
                elif info.filename == "Project_xml":
                    data = re.sub(
                        rb"<author>[^<]*</author>", b"<author></author>", data
                    )
                target.writestr(info, data)
        tmp.replace(path)
        print(f"{path}: configured")


if __name__ == "__main__":
    main(sys.argv[1:])
