"""Offline German -> English glossary for lunch-menu text, so common dishes/ingredients need no network request.

translate_segment() returns None when any word is unknown (caller falls back to the online translator).
fix_leftovers() patches German words that an online translator left untouched.
"""
import re

_RAW = """
# Swiss / regional dishes
älplermagronen = Alpine macaroni
älplermakkaroni = Alpine macaroni
rösti = Rösti
spätzle = spaetzle
knöpfli = spaetzle
chnöpfli = spaetzle
zürigschnetzlets = Zurich-style sliced veal
züri geschnetzeltes = Zurich-style sliced veal
geschnetzeltes = sliced meat
käsewähe = cheese tart
wähe = tart
fondue = fondue
raclette = raclette
cervelat = cervelat
bratwurst = bratwurst
ghackets = minced meat
hackbraten = meatloaf
hackfleisch = minced meat
hörnli = macaroni
capuns = capuns
pizokel = pizokel
birchermüesli = Bircher muesli
müesli = muesli
apfelmus = applesauce
apfelkompott = apple compote
apfelkuchen = apple cake
rahmsauce = cream sauce
rahmspinat = creamed spinach
randensalat = beetroot salad
rotkraut = red cabbage
rotkohl = red cabbage
weisskohl = white cabbage
sauerkraut = sauerkraut
friseesalat = frisée salad
nüsslisalat = lamb's lettuce
feldsalat = lamb's lettuce
menüsalat = side salad
schwedische art = Swedish style
nach art = style
# dish words
suppe = soup
salat = salad
sauce = sauce
sosse = sauce
sose = sauce
soße = sauce
braten = roast
ragout = ragout
eintopf = stew
auflauf = gratin
gratin = gratin
pfanne = pan
curry = curry
püree = purée
stock = mash
dessert = dessert
kuchen = cake
torte = cake
glace = ice cream
creme = cream
crème = cream
mousse = mousse
kompott = compote
omelette = omelette
burger = burger
pizza = pizza
pasta = pasta
nudeln = noodles
spaghetti = spaghetti
penne = penne
lasagne = lasagne
gnocchi = gnocchi
risotto = risotto
reis = rice
couscous = couscous
couscouspfanne = couscous pan
polenta = polenta
teigtaschen = dumplings
tandoori = tandoori
samosas = samosas
tofu = tofu
tempeh = tempeh
falafel = falafel
hummus = hummus
brot = bread
brötchen = bread roll
wrap = wrap
sandwich = sandwich
# meat / fish
rind = beef
rinds = beef
rindfleisch = beef
rindsstroganoff = beef stroganoff
rindsgeschnetzeltes = sliced beef
schwein = pork
schweinefleisch = pork
schweinsbraten = roast pork
lamm = lamb
lammragout = lamb ragout
kalb = veal
kalbfleisch = veal
poulet = chicken
huhn = chicken
hähnchen = chicken
geflügel = poultry
pute = turkey
truthahn = turkey
ente = duck
wild = venison
fleisch = meat
wurst = sausage
schinken = ham
speck = bacon
lachs = salmon
thon = tuna
thunfisch = tuna
fisch = fish
forelle = trout
egli = perch
garnelen = prawns
crevetten = prawns
# vegetables / fruit / dairy
gemüse = vegetable
gemüsereis = vegetable rice
kartoffel = potato
kartoffeln = potatoes
süsskartoffel = sweet potato
süsskartoffeln = sweet potatoes
tomate = tomato
tomaten = tomatoes
gurke = cucumber
gurken = cucumbers
karotte = carrot
karotten = carrots
rüebli = carrots
zwiebel = onion
zwiebeln = onions
röstzwiebeln = fried onions
knoblauch = garlic
lauch = leek
spinat = spinach
blattspinat = leaf spinach
blumenkohl = cauliflower
broccoli = broccoli
brokkoli = broccoli
kohl = cabbage
kürbis = pumpkin
zucchetti = zucchini
zucchini = zucchini
aubergine = aubergine
auberginen = aubergines
peperoni = peppers
paprika = pepper
pilze = mushrooms
champignons = mushrooms
erbsen = peas
bohnen = beans
linsen = lentils
kichererbsen = chickpeas
mais = corn
mangold = chard
fenchel = fennel
sellerie = celery
spargel = asparagus
rucola = rocket
datteln = dates
nüsse = nuts
nuss = nut
mandeln = almonds
apfel = apple
birne = pear
banane = banana
beeren = berries
zitrone = lemon
orange = orange
ananas = pineapple
käse = cheese
feta = feta
mozzarella = mozzarella
gorgonzola = gorgonzola
parmesan = parmesan
joghurt = yoghurt
quark = quark
rahm = cream
butter = butter
ei = egg
eier = eggs
räucher = smoked
geräucherter = smoked
räuchertofu = smoked tofu
gebraten = fried
gebratene = fried
gebratener = fried
gebackene = baked
gebackener = baked
geschmorte = braised
geschmortes = braised
geschmorter = braised
gegrillt = grilled
gegrillte = grilled
gegrillter = grilled
frittiert = deep-fried
hausgemachte = homemade
hausgemachten = homemade
hausgemachter = homemade
zartes = tender
zarte = tender
indische = Indian
indischer = Indian
thailändisch = Thai
thailändische = Thai
asiatisch = Asian
griechisch = Greek
italienisch = Italian
vegan = vegan
vegetarisch = vegetarian
# extras / labels
allergene = allergens
zur wahl = choice of
mittags-hit = lunch special
wochenhit = weekly special
tagesmenü = menu of the day
menü = menu
vorspeise = starter
beilage = side dish
beilagen = sides
sauerrahm = sour cream
essig = vinegar
öl = oil
pesto = pesto
salsa = salsa
pickles = pickles
lupine = lupin
senf = mustard
soja = soy
gluten = gluten
sesam = sesame
milch = milk
laktose = lactose
sellerie = celery
linsensuppe = lentil soup
gemüsesuppe = vegetable soup
tomaten salsa = tomato salsa
tomatensuppe = tomato soup
kartoffelsuppe = potato soup
# weekdays
montag = Monday
dienstag = Tuesday
mittwoch = Wednesday
donnerstag = Thursday
freitag = Friday
samstag = Saturday
sonntag = Sunday
# already English / codes
daily lunch = Daily lunch
weekly specials = Weekly specials
veggie = Veggie
veggies = Veggies
asian = Asian
mediterranean = Mediterranean
traditional = Traditional
classic = Classic
add-on = Add-on
add-on ii = Add-on II
eu = EU
ch = CH
# connectors
mit = with
und = and
oder = or
dazu = with
auf = on
vom = from the
ab = from
"""

GLOSSARY = {}
for _line in _RAW.splitlines():
    if "=" in _line and not _line.startswith("#"):
        _k, _v = _line.split("=", 1)
        GLOSSARY[_k.strip().lower()] = _v.strip()

_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*|\d+(?:[.,]\d+)*")
_MAXGRAM = 3
_LINK = ("", "s", "n", "en", "e")


def _split_compound(word):
    """'gemüsecurry' -> 'vegetable curry' when both halves are glossary words, else None."""
    for i in range(3, len(word) - 2):
        left, right = word[:i], word[i:]
        if right not in GLOSSARY:
            continue
        for link in _LINK:
            if link and not left.endswith(link):
                continue
            stem = left[:len(left) - len(link)] if link else left
            if stem in GLOSSARY and len(stem) >= 3:
                return GLOSSARY[stem] + " " + GLOSSARY[right]
    return None


def _lookup(tokens, i):
    """Longest glossary match starting at token i -> (english, tokens consumed) or None."""
    for n in range(min(_MAXGRAM, len(tokens) - i), 0, -1):
        key = " ".join(t.lower() for t in tokens[i:i + n])
        if key in GLOSSARY:
            return GLOSSARY[key], n
    if len(tokens[i]) > 6:
        comp = _split_compound(tokens[i].lower())
        if comp:
            return comp, 1
    return None


def _shape(text, src, first):
    if src.isupper() and len(src) > 1:
        return text.upper()
    # keep proper-noun capitals, otherwise lowercase mid-string words
    out = " ".join(w if any(c.isupper() for c in w) else w.lower() for w in text.split())
    return out[:1].upper() + out[1:] if first else out


def translate_segment(seg, first=True):
    """Translate seg entirely from the glossary, or None if any word is unknown."""
    tokens = _WORD.findall(seg)
    if not tokens or not any(t[0].isalpha() for t in tokens):
        return None
    out, last, i = [], 0, 0
    spans = [m.span() for m in _WORD.finditer(seg)]
    while i < len(tokens):
        if tokens[i][0].isdigit():
            i += 1
            continue
        hit = _lookup(tokens, i)
        if not hit:
            return None
        en, n = hit
        start, end = spans[i][0], spans[i + n - 1][1]
        out.append(seg[last:start] + _shape(en, seg[start:end], first and not out))
        last = end
        i += n
    out.append(seg[last:])
    return "".join(out)


def fix_leftovers(text):
    """Replace German glossary words an online translator left in its English output."""
    def sub(m):
        w = m.group(0)
        en = GLOSSARY.get(w.lower())
        if not en or en.lower() == w.lower() or w.lower() in ("ab", "auf", "mit", "und", "oder", "vom", "ei", "stock", "wild", "orange", "creme"):
            return w
        return en.upper() if w.isupper() and len(w) > 1 else (en[:1].upper() + en[1:] if w[0].isupper() else en)
    return _WORD.sub(sub, text)
