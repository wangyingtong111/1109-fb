from jinja2 import nodes
from jinja2.ext import Extension


class StandaloneTag(Extension):
    tags = set()

    def parse(self, parser):
        token = next(parser.stream)
        self.lineno = token.lineno
        self.template = getattr(parser, "name", "template.sv")
        return nodes.Output([self.call_method("render")], lineno=token.lineno)
