"""The narrated tour, the site's video overview ("Start here"): the words, a caption at a time, in English as spoken and in Czech.

Draft 13, 26 December 2026. Thirteen parts. Each part is a list of (English, Czech) pairs: the English pieces, joined
by spaces, are exactly what the voice reads; each pair is one caption on screen. IPA is what the voice is given in
place of a name as written, so that it is said as it is said at home.

The tone is the site's own: plain and matter of fact. It says what is here and what was done, gives the numbers,
and leaves the praise out. Every number is one a page of the site shows (About prints the counts of part 10).
"""
PARTS = [
    ("Welcome", [("/", "Home")], [
        ("Welcome.", "Vítejte."),
        ("This is the Konečný family, all in one place.", "Tohle je rodina Konečných, celá na jednom místě."),
        ("Nearly six hundred people so far, over more than four centuries:", "Zatím skoro šest set lidí, během více než čtyř století:"),
        ("from a passenger on the Mayflower, and villages in Bohemia and Moravia, to those of us here today.",
         "od cestujícího na lodi Mayflower a vesnic v Čechách a na Moravě až po nás, kteří tu jsme dnes."),
        ("And it isn't just names.", "A nejsou to jen jména."),
        ("Each fact shows the record behind it, or says plainly that there isn't one yet.",
         "U každého údaje je vidět záznam, o který se opírá, nebo je rovnou napsáno, že zatím žádný není."),
        ("Let me show you around. It takes a few minutes.", "Provedu vás tu. Zabere to pár minut."),
    ]),
    ("Find someone", [("/people/", "People, A to Z"), ("/search/", "Search")], [
        ("Start with a name: yours, a grandparent's, or a village.", "Začněte jménem: svým, prarodiče, nebo jménem vesnice."),
        ("Type it in the search box, then tap the one you want.", "Napište je do vyhledávání a klepněte na to, které hledáte."),
        ("Accents don't matter, so a name typed without them is still found.", "Na háčcích a čárkách nezáleží: jméno napsané bez nich se najde také."),
        ("Or open People for everyone, A to Z.", "Nebo otevřete People: všichni od A do Z."),
    ]),
    ("A person's page", [("/person/I0145/", "Petr Pavel Konečný")], [
        ("Each person has a page.", "Každý člověk má svou stránku."),
        ("This is Petr Pavel Konečný, known in America as Peter.", "Tohle je Petr Pavel Konečný, v Americe známý jako Peter."),
        ("He was born in Svatý Štěpán, in Moravia, and sailed to New York in 1913 on the Kaiser Wilhelm the Second.",
         "Narodil se ve Svatém Štěpánu na Moravě a roku 1913 připlul do New Yorku na lodi Kaiser Wilhelm II."),
        ("First comes his life in a few sentences, then his family:", "Nejdřív je tu jeho život v několika větách, pak rodina:"),
        ("parents, brothers and sisters, wife and children.", "rodiče, sourozenci, manželka a děti."),
        ("Tap any name to go there.", "Klepnutím na jméno přejdete na jeho stránku."),
    ]),
    ("How sure, and who has checked", [("/person/I0145/#life", "Peter's facts, with the evidence"), ("/about/", "How this site works")], [
        ("Below the family is every fact we have, with the records it comes from.", "Pod rodinou jsou všechny údaje, které máme, i se záznamy, ze kterých pocházejí."),
        ("Two marks sit beside each fact.", "U každého údaje jsou dvě značky."),
        ("The dots are the confidence: how strong the evidence is.", "Tečky ukazují spolehlivost: jak silný je doklad."),
        ("The stamp says whether anyone has checked.", "Razítko říká, jestli to někdo zkontroloval."),
        ("Reviewed: a person has checked it against the record.", "Reviewed: člověk to porovnal se záznamem."),
        ("AI-checked: a computer check found no conflict.", "AI-checked: počítačová kontrola nenašla rozpor."),
        ("Unreviewed: nobody has looked yet, which doesn't mean it's wrong.", "Unreviewed: zatím se na to nikdo nedíval, což neznamená, že je to špatně."),
        ("Needs a look: something doesn't fit, and the page says what.", "Needs a look: něco nesedí a stránka říká co."),
    ]),
    ("The family tree", [("/tree/", "The family tree")], [
        ("The family tree is everyone in one picture, and you can walk through it.", "Rodokmen ukazuje všechny v jednom obrázku a dá se jím procházet."),
        ("Tap a person, then Father or Mother to step back a generation, or Children to come forward.",
         "Klepněte na osobu, pak na Father nebo Mother o generaci zpět, nebo na Children o generaci vpřed."),
        ("Find your own name and choose This is me.", "Najděte své jméno a zvolte This is me."),
        ("From then on the tree starts with you,", "Od té chvíle strom začíná u vás"),
        ("and it tells you how you're related to anyone in it, from a great-grandfather to a third cousin.",
         "a řekne vám, jak jste příbuzní s kýmkoli v něm, od pradědečka po bratrance ze třetího kolena."),
    ]),
    ("Family lines", [("/lines/", "The family lines"), ("/line/wood/", "The Wood line")], [
        ("Family lines follows one line at a time, a generation to a step.", "Family lines sleduje vždy jednu linii, generaci po generaci."),
        ("There are six: Konečný, Tauber, Wood, Toepel, Hansen and Morris.", "Je jich šest: Konečný, Tauber, Wood, Toepel, Hansen a Morris."),
        ("The Wood line runs fourteen generations, back to John Howland, who came on the Mayflower in 1620.",
         "Linie Woodů má čtrnáct generací a vede k Johnu Howlandovi, který roku 1620 připlul na lodi Mayflower."),
        ("Two of the family joined the Mayflower Society on that line in the 1970s;", "Dva z rodiny díky té linii vstoupili v sedmdesátých letech do Mayflower Society;"),
        ("original papers for two of its generations are still being sought.", "pro dvě její generace se původní doklady stále hledají."),
        ("It makes us distant cousins of presidents, poets, and Humphrey Bogart.", "Jsme díky ní vzdálení příbuzní prezidentů, básníků a Humphreyho Bogarta."),
        ("The Czech lines go back to villages in Moravia and Bohemia, through parish registers from as early as 1740.",
         "České linie vedou do vesnic na Moravě a v Čechách, přes matriky sahající až k roku 1740."),
    ]),
    ("Roots", [("/roots/", "Roots")], [
        ("Roots answers the question everyone asks: how Czech am I?", "Roots odpovídá na otázku, kterou si klade každý: jak moc jsem Čech?"),
        ("It adds up where your ancestors were born, and gives the answer in percentages.", "Sečte, kde se narodili vaši předkové, a odpoví v procentech."),
        ("Frank, Peter's son, was all Czech:", "Frank, Petrův syn, byl celý Čech:"),
        ("half Bohemian through his mother, Anna Tauber, and half Moravian through his father.", "napůl z Čech po matce, Anně Tauberové, a napůl z Moravy po otci."),
        ("Roots also says how much isn't traced yet.", "Roots také říká, kolik ještě není dohledáno."),
        ("It's the paper trail, not DNA.", "Vychází z dokladů, ne z DNA."),
    ]),
    ("The map and the timeline", [("/map/", "The map"), ("/timeline/", "The timeline")], [
        ("The Map shows where the family lived, year by year.", "Mapa ukazuje, kde rodina žila, rok po roce."),
        ("Press Play and four centuries go by:", "Stiskněte Play a přeběhnou čtyři století:"),
        ("Plymouth, the villages of Mostiště in Bohemia and Svatý Štěpán in Moravia, the crossings, Wisconsin.",
         "Plymouth, vesnice Mostiště v Čechách a Svatý Štěpán na Moravě, cesty přes oceán, Wisconsin."),
        ("The Timeline lists the same events in order:", "Timeline uvádí tytéž události popořadě:"),
        ("more than nine hundred of them, from 1565 to today.", "je jich přes devět set, od roku 1565 po dnešek."),
    ]),
    ("Stories and documents", [("/stories/", "Family stories"), ("/artifacts/", "The family archive")], [
        ("Stories has the soldiers, from the Revolutionary War to the World Wars;", "Stories má vojáky, od americké války za nezávislost po světové války;"),
        ("the ships; the old villages; and those famous cousins.", "lodě; staré vesnice; a ty slavné příbuzné."),
        ("Documents is the family archive: more than six hundred records.", "Documents je rodinný archiv: přes šest set záznamů."),
        ("Census pages, parish registers, ship lists and newspapers,", "Sčítací archy, matriky, lodní seznamy a noviny,"),
        ("with what each one says and who it names.", "a u každého, co v něm stojí a koho jmenuje."),
    ]),
    ("What it took", [("/sources/", "The sources"), ("/research/", "Where the research stands")], [
        ("A word about what it took.", "Pár slov o tom, co to obnášelo."),
        ("Many of these records are in no index at all.", "Mnohé z těch záznamů nejsou v žádném rejstříku."),
        ("The Czech parish registers had to be found page by page, in old handwriting,", "České matriky bylo třeba projít stránku po stránce, ve starém rukopisu,"),
        ("in Czech, Latin and German, then deciphered and translated.", "česky, latinsky a německy, a pak rozluštit a přeložit."),
        ("Ship lists were read line by line, because the indexes get the names wrong:", "Lodní seznamy se četly řádek po řádku, protože rejstříky jména komolí:"),
        ("Tauber turns up as Tanber, and as Pauber.", "Tauber se v nich objevuje jako Tanber i jako Pauber."),
        ("So far: over four hundred sources, five hundred images of records,", "Zatím: přes čtyři sta pramenů, pět set snímků záznamů"),
        ("and a hundred thousand words of transcriptions and notes.", "a sto tisíc slov přepisů a poznámek."),
        ("More than a thousand citations have been checked, one by one, against the facts they support.",
         "Přes tisíc citací bylo jednu po druhé porovnáno s údaji, které dokládají."),
    ]),
    ("Living relatives", [("/about/", "What is here, and what is not")], [
        ("The site is careful with the living.", "K žijícím jsou stránky ohleduplné."),
        ("If you're living, it shows your name, your family links and your roots, and that's all.", "Pokud žijete, ukazují vaše jméno, rodinné vazby a kořeny, a to je vše."),
        ("No dates, no places, no photos.", "Žádná data, žádná místa, žádné fotografie."),
        ("Children under eighteen aren't named at all.", "Děti do osmnácti let nejsou jmenovány vůbec."),
        ("If you'd rather not be listed, tell Chris.", "Pokud tu být nechcete, řekněte Chrisovi."),
    ]),
    ("On a phone", [("/cs/", "Česky: the welcome in Czech")], [
        ("It all works on a phone.", "Všechno funguje i na telefonu."),
        ("The Menu button lists every section, and the A plus button makes the type bigger.", "Tlačítko Menu ukáže všechny oddíly a tlačítko A+ zvětší písmo."),
        ("For our Czech family there is a welcome in Czech.", "Pro naši českou rodinu je tu přivítání v češtině."),
        ("Look for Česky, at the foot of the Menu.", "Hledejte Česky, úplně dole v Menu."),
    ]),
    ("Can you help?", [("/research/", "Research: can you help?")], [
        ("One last thing.", "Ještě jedna věc."),
        ("This is never finished, and that's the best part.", "Tohle není nikdy hotové, a to je na tom to nejlepší."),
        ("The site is rebuilt every night with whatever was found that day.", "Stránky se každou noc sestavují znovu, se vším, co se ten den našlo."),
        ("A good deal of it came from the family:", "Hodně z toho přišlo od rodiny:"),
        ("a reunion book, old papers, a chart typed up years ago.", "kniha z rodinného srazu, staré papíry, rodokmen napsaný před lety na stroji."),
        ("If you have something, it belongs here too.", "Pokud něco máte, patří to sem také."),
        ("The Research page has a list called Can you help:", "Na stránce Research je seznam Can you help:"),
        ("questions a relative might answer with a photo, a letter, or a name on the back of a picture.",
         "otázky, na které může příbuzný odpovědět fotografií, dopisem nebo jménem na zadní straně snímku."),
        ("If something is wrong, or someone is missing, write to Chris.", "Pokud je něco špatně nebo někdo chybí, napište Chrisovi."),
        ("Thanks for looking.", "Díky, že jste se dívali."),
        ("Now go and find yourself in it.", "A teď se tu běžte najít."),
    ]),
]
IPA = [  # longest first
    ("Petr Pavel Konečný", "/ˈpɛtr/ /ˈpavɛl/ /ˈkonɛtʃniː/"), ("Svatý Štěpán", "/ˈsvatiː/ /ˈʃtjɛpaːn/"), ("Kaiser Wilhelm", "/ˈkaɪzər/ /ˈvɪlhɛlm/"),
    ("Konečný", "/ˈkonɛtʃniː/"), ("Mostiště", "/ˈmostjɪʃtjɛ/"), ("Tauber", "/ˈtaʊbɛr/"), ("Tanber", "/ˈtanbɛr/"), ("Pauber", "/ˈpaʊbɛr/"),
    ("Toepel", "/ˈtoʊpəl/"), ("Howland", "/ˈhaʊlənd/"), ("Plymouth", "/ˈplɪməθ/"), ("Česky", "/ˈtʃɛskɪ/"),
]
TITLES = [p[0] for p in PARTS]
TEXTS = [" ".join(en for en, _cs in p[2]) for p in PARTS]
TEXTS_CS = [" ".join(cs for _en, cs in p[2]) for p in PARTS]


def spoken(text):
    for name, ipa in IPA:
        text = text.replace(name, ipa)
    return text


def prompt():
    out = ["[warmly] [calmly] " + spoken(TEXTS[0])]
    out += ["[long pause] [warmly] " + spoken(t) for t in TEXTS[1:]]
    return "\n\n".join(out)


if __name__ == "__main__":
    words = sum(len(t.split()) for t in TEXTS)
    print(len(PARTS), "parts,", words, "words,", len(prompt()), "characters to the voice; about", round(words * 0.378), "s at the last takes' pace")
    for k, (t, p) in enumerate(zip(TEXTS, PARTS), 1):
        longest = max(len(en) for en, _ in p[2]); longest_cs = max(len(cs) for _, cs in p[2])
        print(f"{k:2d}. {p[0]:30s} {len(t.split()):3d} words, {len(p[2]):2d} captions, longest {longest} / {longest_cs} cs")
