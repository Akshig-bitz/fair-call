"""The everyday words Fair Call knows: household things, and words that never are one."""

# The last word of a thing's name, so "table" also covers a study table or a dining table.
THINGS = set("""
    bed mattress pillow blanket quilt bedsheet cot crib hammock
    sofa couch settee futon armchair recliner chair stool bench bag beanbag ottoman
    table desk shelf bookshelf bookcase rack cabinet cupboard wardrobe almirah closet dresser drawer trunk
    mirror carpet rug mat curtain blind lamp light lantern chandelier
    fridge refrigerator freezer microwave oven stove hob cooker cooktop induction fryer toaster kettle
    mixer blender grinder juicer machine maker dishwasher washer dryer vacuum cleaner iron
    fan cooler conditioner ac heater geyser purifier filter inverter generator router modem
    tv television laptop computer pc monitor keyboard mouse printer scanner speaker soundbar headphone earphone
    projector camera phone mobile tablet ipad playstation xbox console radio stereo player turntable drone telescope
    pan pot wok plate bowl dish cutlery utensil crockery glass mug cup jug bottle spoon fork knife cylinder bucket
    dustbin bin basket tray container
    bicycle cycle bike scooter scooty motorbike motorcycle car van skateboard helmet pram stroller
    guitar piano violin drum ukulele flute harmonium tabla sitar
    painting picture poster frame clock watch ring necklace bracelet earring jewellery jewelry album
    book game puzzle chessboard toy lego doll plant vase pen map
    suitcase luggage backpack umbrella tent ladder toolbox tool drill hammer
    dumbbell weight treadmill bat racket ball football net board tripod
    stand holder case box set unit cover trolley charger cable adapter remote
    loveseat duvet comforter towel statue sculpture artwork aquarium silverware grill barbecue bbq
    crockpot roomba dyson macbook imac kindle nintendo wii ps4 ps5 headset airpods soundbox
    truck suv jeep boat kayak canoe trailer camper motorhome mower lawnmower snowboard surfboard hoverboard
    house apartment condo cabin cottage jacket coat shoe calculator whiteboard elliptical peloton
    cat dog fish parrot rabbit hamster horse
""".split())

# These are things too, but people also say them all the time: "all set", "watch out", "in case".
ORDINARY = set("""
    set case light watch ring game weight net ball board map unit stand holder maker cleaner filter player
    picture glass box frame tool drill bat pen mouse cover iron plant blind trunk mat drum plate
    house apartment remote
""".split())

# Two known words that are really one thing.
ONE_THING = {
    "table lamp", "desk lamp", "bed lamp", "table fan", "sofa bed", "desk chair", "tv table",
    "computer table", "laptop table", "bed table", "computer chair", "computer desk", "mixer grinder",
    "fish tank", "phone holder", "plant pot", "glass table", "book shelf", "cooler fan", "light bulb",
    "board game", "tv remote", "house plant", "dog house", "dog bed", "cat tree", "bike helmet", "car stereo",
}

# These join onto the word before them: a lamp stand, a tea set, a guitar case.
JOINERS = set("stand holder case box set unit cover charger rack frame bag board trolley shelf".split())

# Different words for the same thing, so "the cycle" finds the bicycle.
SAME_THING = [
    {"cycle", "bicycle", "bike"}, {"fridge", "refrigerator", "freezer"}, {"sofa", "couch", "settee"},
    {"tv", "television", "telly"}, {"desk", "table"}, {"cupboard", "wardrobe", "almirah", "closet"},
    {"cooker", "stove", "hob"}, {"ac", "aircon", "conditioner"}, {"phone", "mobile"}, {"rug", "carpet"},
    {"scooter", "scooty"}, {"laptop", "computer"},
]

# What the phone line often turns a thing into. None of these could be a shared thing themselves.
MISHEARD = {
    "fun": "fan", "farm": "fan", "fund": "fan", "lam": "lamp", "lamb": "lamp", "lump": "lamp",
    "limp": "lamp", "french": "fridge", "bridge": "fridge", "frig": "fridge", "dusk": "desk", "disk": "desk",
    "disc": "desk", "bad": "bed", "rag": "rug", "rock": "rug", "cattle": "kettle", "settle": "kettle",
    "psycho": "cycle", "recycle": "cycle", "sickle": "cycle", "cheer": "chair", "sofar": "sofa", "sova": "sofa",
    "matress": "mattress", "wordrobe": "wardrobe",
}

MONEY = set("""
    rupee rupees rs inr dollar dollars euro euros pounds money cash bill bills rent deposit loan loans debt debts
    emi salary savings payment payments
""".split())

# Words that can stand around a thing's name without being part of it: "ok, just share the fridge".
PADDING = set("""
    a an the my our your his her their some any this that these those it its it's that's there there's here
    ok okay yes yeah yep yup no nope um uh umm uhh hmm er ah oh so well just also and or then plus with too as
    i we you he she they i'm i've i'd i'll we've we'd we're you're they're us me him them all both only even
    want wants wanted would like need needs have has had got gotta getting get own owns share shares sharing
    split splitting divide dividing give take put add adding ard ad ed at include remove please maybe probably
    basically actually really very quite pretty super like can could will should let let's lets do does did don't
    is are am was were be been to of for from in on into off out by about again now still
    thing things item items list say said tell think guess know mean see wait sorry hi hello hey thanks thank
    more another next else extra one 1 's
""".split())

# Ordinary talk. A run of words with one of these in it is a sentence, not the name of a thing.
TALK = PADDING | set("""
    able after ago ahead almost alone already alright always anybody anyone anything anyway aren't around ask asked
    away back because before being believe best better between big broken but call called calling came can't cannot
    carry change changed changes changing choose come coming complete confused continue cool correct couldn't course
    decide definitely didn't different doesn't doing done down each easy either end enough entire equal every
    everybody everyone everything exactly fair far feel few final find fine finish finished first flat flatmate
    flatmates forget forgot friend friends full gave gets go goes going gone gonna good great guys hang happened
    happy hard hasn't hate haven't hear heard help hold home hope how i'd idea if important instead isn't job
    keep kind last later least leave left less life listen little live living long look looking looks lose lot love
    lovely made make makes many matter may mine minute missed missing mistake moment most move moving much must myself
    name never new nice nobody none not nothing number object objects of off often old once ones open option options
    original other others ours people perfect person place play point possible prefer problem question quick quickly
    rather read ready reason repeat replace right roommate roommates same save second seconds seems separate shall
    should shouldn't show side simple since skip small somebody someone something sometimes somewhere soon sort
    speak start started stay stop stuff such sure swap swaps swapped switch talk talking tell than that'll themselves they'd
    they'll third though thought through time times today together told tomorrow tonight took total totally true
    try trying understand unless until use used using usual usually wasn't way ways week weren't what
    what's whatever when where which while who who's whole whose why wireless without won't word words work working
    works worth wouldn't wrong years yesterday yet yours yourself
    example examples instance sample demo pick picks picking surprise trade trading exchange cancel legal advice mind
    minutes moment weather noise joke story understand question answer answers yep nah hundred thousand lakh
    up down over under inside outside upstairs downstairs near above below through behind
    buy buying bought sell selling sold pay paid paying borrow borrowed broke inherited belong belongs owned
    month months weekend usual normal regular
    furniture appliance appliances belongings possessions chores
    sister brother sisters brothers mom mum mother dad father parents son daughter kid kids child children baby
    wife husband partner girlfriend boyfriend ex cousin cousins uncle aunt grandma grandpa grandmother grandfather
    neighbour neighbor landlord landlady colleague colleagues family relatives guys girls boys boy girl man woman
    men women housemate housemates roomie roomies
""".split())

# Where things are kept. "The kitchen table" is a thing, but "the kitchen" isn't.
PLACES = set("""
    kitchen bedroom bathroom room rooms living hall hallway balcony garage garden office basement attic building
    hostel dorm college university school
""".split())

# If one of these comes with a word we don't know, it's a sentence and not a name: "we bought", "they moved".
SENTENCE = set("""
    i we you he she they it i'm i've i'd i'll we've we'd we're you're they're us me him them who what when where
    have has had need want like get got own share split divide give take put is are was were be been do does did
    can could will should let lets let's to for from in on at into of about if because
""".split())

# "Add something" doesn't say what to add.
VAGUE = PADDING | set("""
    something anything someone things stuff object objects other others few couple new different few bit everything
    nothing last final first change changes option options word words name whole entire something's
""".split())

# Words worth telling the phone line to expect. The recogniser works best with a short list.
EXPECT = [
    "fan", "lamp", "fridge", "sofa", "desk", "bed", "rug", "chair", "study table", "dining table", "coffee table",
    "mattress", "cupboard", "wardrobe", "bookshelf", "shoe rack", "microwave", "oven", "kettle", "mixer", "toaster",
    "cooker", "gas stove", "washing machine", "vacuum cleaner", "TV", "laptop", "monitor", "speaker", "router",
    "bicycle", "cycle", "scooter", "guitar", "clock", "mirror", "curtains", "heater", "cooler", "bean bag",
]
