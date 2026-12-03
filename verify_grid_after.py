from docx import Document
from docx.grid import GridState
from docx.oxml.ns import nsdecls
from docx.oxml.parser import parse_xml

xml = (
    f"<w:tbl {nsdecls('w')}>"
    "<w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>"
    "<w:tr><w:trPr><w:gridAfter w:val='1'/></w:trPr>"
    "<w:tc><w:p><w:r><w:t>X</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
)
doc = Document()
doc._body._element.append(parse_xml(xml))
t = doc.tables[0]

occupied = t.grid_position(0, 0)
missing = t.grid_position(0, 1)

assert occupied.state is GridState.OCCUPIED and occupied.declaration.text == "X"
assert missing.state is GridState.MISSING and missing.declaration is None
print("PASS trailing gridAfter position reported missing")
