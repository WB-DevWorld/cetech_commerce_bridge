# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The mark inside a picture that says it was made or changed with AI.

Google asks shops to leave it in: IPTC's ``DigitalSourceType``, kept in the file's XMP, or the same word in
a signed Content Credentials block (C2PA). The rest of both can name people and places, and a signature
does not outlive a new size. So neither is copied: the one word is read, only if it is one of IPTC's
words for AI, and written into a new, otherwise empty XMP.
"""

import re

LIST = "http://cv.iptc.org/newscodes/digitalsourcetype/"
# The clearest first: it is the one kept when a file has several.
WORDS = {
	word.lower(): word
	for word in (
		"trainedAlgorithmicMedia",
		"compositeWithTrainedAlgorithmicMedia",
		"compositeSynthetic",
		"algorithmicMedia",
	)
}
_WORD = "|".join(sorted(WORDS, key=len, reverse=True)).encode()
# With its address, wherever it stands: every form of XMP, and the C2PA block, whose text is not packed. In a
# C2PA block a letter may follow the word at once, so nothing is asked of what comes after it.
WITH_ADDRESS = re.compile(rb"cv\.iptc\.org/newscodes/digitalsourcetype/(" + _WORD + rb")", re.I)
# The word alone, as some tools write it: an attribute, with either quote, or an element.
ALONE = re.compile(rb"""DigitalSourceType\s*(?:=\s*["']|>)\s*(""" + _WORD + rb""")\s*["'<]""", re.I)
XMP = (
	'<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
	'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
	'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
	'<rdf:Description rdf:about="" xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/">'
	"<Iptc4xmpExt:DigitalSourceType>{word}</Iptc4xmpExt:DigitalSourceType>"
	"</rdf:Description></rdf:RDF></x:xmpmeta>"
	'<?xpacket end="w"?>'
)


def mark_of(image, content):
	"""The XMP to write into every size of a picture: its mark alone, or nothing (``b""``).

	``image`` is the opened picture and ``content`` its file. A PNG may pack its XMP, which only the
	opened picture shows unpacked.
	"""
	for held in (image.info.get("xmp"), image.info.get("XML:com.adobe.xmp"), content):
		if isinstance(held, str):
			held = held.encode("utf-8", "ignore")
		found = {
			word.decode().lower() for word in WITH_ADDRESS.findall(held or b"") + ALONE.findall(held or b"")
		}
		if word := next((WORDS[low] for low in WORDS if low in found), None):
			return XMP.format(word=LIST + word).encode()
	return b""
