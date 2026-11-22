"""Pure WordPress export classification shared by migration and image protection.

Only the explicitly verified historic painting category set is classified as
art. News, people, press, events and general photography are editorial.
"""
ART_CATEGORIES = frozenset((
    "SLAVERY", "PLANTS AND NATURE", "FEMINISM",
    "CULTURE AND HERITAGE", "ANIMAL ABSTRACTS", "ABSTRACTS",
    "Uncategorized, ABSTRACTS", "REALISM", "CHILD ART",
))


def artwork_sources(stories):
    return [row for row in stories if row.get("category") in ART_CATEGORIES]
