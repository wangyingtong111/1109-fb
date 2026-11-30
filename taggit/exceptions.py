from django.core.exceptions import MultipleObjectsReturned


class AmbiguousTagError(ValueError, MultipleObjectsReturned):
    """
    Raised when a tag name matches multiple tags case-insensitively and
    strict tag resolution is enabled.
    """

    def __init__(self, tag_input, candidates):
        self.tag_input = tag_input
        self.input = tag_input
        self.value = tag_input
        self.candidates = list(candidates)
        self.tags = self.candidates

        candidate_list = ", ".join(
            f"{tag.name!r} (pk={tag.pk!r})" for tag in self.candidates
        )
        super().__init__(
            f"Ambiguous tag input {tag_input!r}: multiple tags match "
            f"case-insensitively ({candidate_list}). Pass a Tag instance to "
            "select one explicitly."
        )
