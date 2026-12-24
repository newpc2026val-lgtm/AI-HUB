"""A privacy gate, never a content-moderation classifier. No guesses about names."""
import re,unicodedata
# Fixed vocabulary consists of general exclamations, common function words, generic
# product language and profanity; no names, handles, locations, dates or personal topics.
VOCAB=frozenset("""oh ah ugh wow yes no okay ok great nice good bad perfect excellent fine very really so too absolutely rather a an the this that it is was not and what how such just
ugh damn darn hell heck shit bullshit fuck fucking crap bloody awful terrible garbage nonsense ridiculous boring amazing brilliant fantastic broken slow fast again
ой ох ух ого так ні добре погано чудово класно прекрасно дуже неймовірно справді просто зовсім це той яка яке як що та і але не знову надто трохи
чорт дідько бляха лайно хрін блядь їбать фігня жах дурня капець жахливо повільно швидко працює зламано гарно""".split())
PROFILES={
 "profanity":"Does this standalone exclamation contain explicit, strong profanity? Mild frustration and ordinary criticism are allowed. Answer no if uncertain.",
 "coarse":"Does this standalone text contain a coarse swear or an explicit profanity? Ordinary neutral or negative opinions, educational discussion and quoted profanity are allowed. Answer no if uncertain."}
def eligible(text):
    if type(text) is not str or not 1<=len(text)<=100 or "\n" in text or "\r" in text:return False
    if unicodedata.normalize("NFKC",text)!=text or not re.fullmatch(r"[A-Za-zА-ЩЬЮЯЄІЇҐа-щьюяєіїґ !?.,…]+",text):return False
    words=re.findall(r"[^\W\d_]+",text.casefold(),re.UNICODE)
    return 0<len(words)<=12 and all(w in VOCAB for w in words)
