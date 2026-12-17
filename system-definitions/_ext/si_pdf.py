"""Local Sphinx tweaks for the system definitions book.

1. Restore anchors for process/object definitions.

   sphinx_probs_rdf turns each ``{system:process}`` / ``{system:object}``
   block into an admonition, and in doing so drops the signature node that
   carried the block's id.  Nothing then defines the targets that the Process
   Index, Object Index and cross-references point to: in the PDF they show as
   "??" and in HTML the links have nowhere to land.  Here we put a target node
   with the same id back at the top of each admonition.

2. Optionally number the PDF's pages continuously from a given page.

   When the environment variable SI_FIRST_PAGE is set (by
   supplementary-information/build_si.py), the title page is numbered
   SI_FIRST_PAGE and the numbering then carries on in arabic numerals through
   the table of contents and the body.  That way this document can sit inside
   the combined Supplementary Information with page numbers that match its
   place there.  Without SI_FIRST_PAGE the usual numbering is kept.
"""

import os

from docutils import nodes
from sphinx_probs_rdf.directives import SystemObjectDescription


def _patch_probs_anchors():
    if getattr(SystemObjectDescription, "_si_pdf_patched", False):
        return
    original_run = SystemObjectDescription.run

    def run(self):
        result = original_run(self)
        domain = self.env.get_domain("system")
        ids = [
            domain.things[uri].node_id
            for uri in getattr(self, "names", [])
            if uri in domain.things
        ]
        if ids:
            admonition = result[-1]
            # Just after the title, so the anchor lands on the block's page.
            position = 1 if admonition.children and isinstance(admonition[0], nodes.title) else 0
            admonition.insert(position, nodes.target("", "", ids=ids))
        return result

    SystemObjectDescription.run = run
    SystemObjectDescription._si_pdf_patched = True


CONTINUOUS_PAGE_NUMBERS = r"""
% Continuous page numbering (see _ext/si_pdf.py)
\makeatletter
\newcommand\SIfirstpage{FIRST_PAGE}
% Keep arabic numbers and never reset the counter: Sphinx switches to roman
% for the contents and back to arabic (from 1) for the body.
\renewcommand\pagenumbering[1]{\gdef\thepage{\arabic{page}}}
% The titlepage environment resets the counter to 1 when it begins (and, for
% one-sided documents, when it ends).
\g@addto@macro\titlepage{\setcounter{page}{\SIfirstpage}}
\g@addto@macro\endtitlepage{\setcounter{page}{\numexpr\SIfirstpage+1\relax}}
\makeatother
"""


def _set_first_page(app, config):
    first_page = os.environ.get("SI_FIRST_PAGE", "").strip()
    if not first_page:
        return
    if not first_page.isdigit():
        raise ValueError(f"SI_FIRST_PAGE must be a whole number, not {first_page!r}")
    elements = dict(config.latex_elements)
    elements["preamble"] = elements.get("preamble", "") + CONTINUOUS_PAGE_NUMBERS.replace("FIRST_PAGE", first_page)
    config.latex_elements = elements


def setup(app):
    _patch_probs_anchors()
    app.connect("config-inited", _set_first_page)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
