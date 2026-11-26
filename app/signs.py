"""The five warning signs of the threshold baseline, in words."""
SIGNS = (
    ("the account is not known to be permanent", lambda f, p: f["editor_category"] != "permanent"),
    ("few edits by this editor in the last 7 days", lambda f, p: f["edits_7d"] <= p["max_edits_7d"]),
    ("a large share of the page was removed", lambda f, p: f["size_rel"] <= -p["min_removed"]),
    ("no edit summary", lambda f, p: f["empty_comment"] == 1),
    ("earlier edits of this editor were often tagged",
     lambda f, p: f["prior_tag_share"] is not None and f["prior_tag_share"] >= p["min_tag_share"]),
)


def signs(feature_row, params):
    """The signs for one edit, with whether each is present."""
    return [(text, bool(test(feature_row, params))) for text, test in SIGNS]
