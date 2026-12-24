# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The mark inside a picture that says it was made or changed with AI.

Google asks shops to leave it in pictures made with generative AI (IPTC ``DigitalSourceType``, kept in
the file's XMP). The rest of that XMP can name people and places, so it is not copied: the one word is
read, only if it is one of IPTC's words for AI, and written into a new, otherwise empty XMP.
"""

import re

LIST = "http://cv.iptc.org/newscodes/digitalsourcetype/"
WORDS = {
	word.lower(): word
	for word in (
		"trainedAlgorithmicMedia",
		"compositeWithTrainedAlgorithmicMedia",
		"compositeSynthetic",
		"algorithmicMedia",
	)
}
# As an attribute or as an element; the word alone or with its address.
MARK = re.compile(
	rb"""DigitalSourceType\s*(?:=\s*["']|>|\s[^<>]*?resource\s*=\s*["'])\s*"""
	rb"""(?:https?://cv\.iptc\.org/newscodes/digitalsourcetype/)?([A-Za-z]{3,60})\s*["'<]"""
)
XMP = (
	'<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
	'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
	'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
	'<rdf:Description rdf:about="" xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/">'
	"<Iptc4xmpExt:DigitalSourceType>{word}</Iptc4xmpExt:DigitalSourceType>"
	"</rdf:Description></rdf:RDF></x:xmpmeta>"
	'<?xpacket end="w"?>'
)


def mark_of(image):
	"""The XMP to write into every size of an opened picture: its mark alone, or nothing (``b""``)."""
	for held in (image.info.get("xmp"), image.info.get("XML:com.adobe.xmp")):
		if isinstance(held, str):
			held = held.encode("utf-8", "ignore")
		for found in MARK.finditer(held or b""):
			if word := WORDS.get(found.group(1).decode().lower()):
				return XMP.format(word=LIST + word).encode()
	return b""
