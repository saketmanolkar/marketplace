"""Illustrative INR listings. Photo keys are stable even if display names change."""
from dataclasses import dataclass

from .models import CategoryName as Category, ListingType as Type

CATEGORY_TOTALS = {Category.STRING: 8, Category.PERCUSSION: 8, Category.KEYBOARD: 7, Category.WIND: 7}
TYPE_TOTALS = {Type.FIXED_PRICE: 18, Type.AUCTION: 6, Type.AUCTION_BUY_NOW: 6}


@dataclass(frozen=True)
class Terms:
    start: int
    reserve: int
    increment: int
    minutes: int


@dataclass(frozen=True)
class Listing:
    key: str
    category: str
    name: str
    description: str
    specs: dict
    tags: list[str]
    price: int | None
    quantity: int = 1
    terms: Terms | None = None

    @property
    def kind(self):
        if not self.terms:
            return Type.FIXED_PRICE
        return Type.AUCTION if self.price is None else Type.AUCTION_BUY_NOW


# Stable choices for a short, mixed-format demonstration. Minutes from invocation.
DEMO_ENDS = {"sitar": 5, "electric": 7, "saxophone": 9}

PRODUCTS = (
    Listing("sitar", Category.STRING, "Hindustani Concert Sitar",
            "A long-necked sitar for raga practice. Sympathetic strings add a ringing sustain beneath the melody.",
            {"strings": "Playing and sympathetic", "frets": "Movable", "playing_tool": "Mizrab"},
            ["sitar", "Indian classical", "plucked"], None, terms=Terms(14000, 18000, 500, 90)),
    Listing("electric", Category.STRING, "Fender Stratocaster Electric Guitar",
            "A double-cutaway electric guitar for blues leads and clean rhythm parts. Connect to a guitar amp or audio interface.",
            {"strings": 6, "body": "Solid", "output": "Instrument jack"},
            ["Fender", "electric guitar", "blues"], 62000, terms=Terms(35000, 46000, 1000, 120)),
    Listing("twelve-string", Category.STRING, "Yamaha 12-String Acoustic Guitar",
            "Paired strings give strummed chords a bright, layered sound for folk arrangements and vocal accompaniment.",
            {"strings": 12, "courses": 6, "string_material": "Steel"},
            ["Yamaha", "acoustic guitar", "folk"], 24500, 3),
    Listing("bass", Category.STRING, "Fender Precision Bass",
            "A four-string electric bass for laying down steady grooves in rock, funk and soul ensembles.",
            {"strings": 4, "standard_tuning": ["E", "A", "D", "G"], "frets": "Fretted"},
            ["Fender", "bass guitar", "electric"], 68000, terms=Terms(42000, 54000, 1000, 150)),
    Listing("violin", Category.STRING, "Full-Size Acoustic Violin",
            "A full-size violin for scales, bowing exercises and ensemble rehearsals. The unfretted fingerboard allows fine pitch control.",
            {"size": "4/4", "strings": 4, "standard_tuning": ["G", "D", "A", "E"]},
            ["violin", "bowed", "orchestra"], 9500, 4),
    Listing("ukulele", Category.STRING, "Island Soprano Ukulele",
            "A compact soprano ukulele with a bright voice for first chords, singalongs and travel.",
            {"size": "Soprano", "strings": 4, "tuning": "G-C-E-A"},
            ["ukulele", "travel", "beginner"], 2800, 8),
    Listing("cello", Category.STRING, "Full-Size Studio Cello",
            "A bowed bass-register instrument with an adjustable endpin for seated practice and chamber music.",
            {"size": "4/4", "strings": 4, "tuning": "C-G-D-A"},
            ["cello", "orchestra", "chamber music"], None, terms=Terms(28000, 35000, 1000, 180)),
    Listing("banjo", Category.STRING, "Five-String Bluegrass Banjo",
            "A short drone string and a resonant drum head give fingerpicked rolls their distinctive snap.",
            {"strings": 5, "common_tuning": "Open G", "playing_style": "Fingerpicking"},
            ["banjo", "folk", "bluegrass"], 18500, 2),

    Listing("cajon", Category.PERCUSSION, "Natural Wood Box Cajón",
            "Play seated and alternate between the centre and upper corners for bass notes and crisp slaps.",
            {"shell": "Wood", "sound_port": "Rear", "playing_method": "Hands"},
            ["cajon", "acoustic", "hand percussion"], 4650, 6),
    Listing("djembe", Category.PERCUSSION, "Rope-Tuned Djembe",
            "A goblet-shaped hand drum with adjustable rope tension for contrasting bass, tone and slap strokes.",
            {"shell": "Wood", "tuning": "Rope tension", "heads": 1},
            ["djembe", "hand drum", "rhythm"], 12500, terms=Terms(6000, 8500, 250, 45)),
    Listing("bongos", Category.PERCUSSION, "Meinl Wooden Bongo Pair",
            "Two joined hand drums with different pitches for syncopated Latin rhythms and compact acoustic setups.",
            {"drums": 2, "shell": "Wood", "tuning": "Mechanical lugs"},
            ["Meinl", "bongos", "Latin percussion"], 7200, 4),
    Listing("pandeiro", Category.PERCUSSION, "Pandeiro Frame Tambourine",
            "A handheld frame drum with metal jingles for samba patterns, rolls and offbeat accents.",
            {"head": "Single", "jingles": "Metal", "format": "Handheld frame"},
            ["tambourine", "pandeiro", "samba"], 1950, 7),
    Listing("snare", Category.PERCUSSION, "Studio Acoustic Snare Drum",
            "A drum with switchable snare wires for a sharp backbeat or an open drum tone during practice.",
            {"heads": 2, "snare_wires": True, "tuning": "Tension rods"},
            ["snare", "drums", "acoustic"], 8600, 3),
    Listing("maracas", Category.PERCUSSION, "Natural Maracas Pair",
            "A pair of handled shakers for keeping a steady pulse or playing alternating accents in a rhythm group.",
            {"pieces": 2, "action": "Shaken", "grip": "Handle"},
            ["maracas", "shakers", "Latin percussion"], 850, 8),
    Listing("tabla", Category.PERCUSSION, "Meinl Tabla Set",
            "A paired dayan and bayan for practising bols, pitch bends and accompaniment in Hindustani music.",
            {"drums": 2, "parts": ["Dayan", "Bayan"], "playing_method": "Hands"},
            ["Meinl", "tabla", "Indian classical"], None, terms=Terms(11000, 15000, 500, 60)),
    Listing("drums", Category.PERCUSSION, "Acoustic Stage Drum Kit",
            "A full acoustic setup for band practice, with a kick, snare, toms and cymbals for fills and grooves.",
            {"type": "Acoustic", "components": ["Bass drum", "Snare", "Toms", "Cymbals"]},
            ["drum kit", "stage", "rock"], None, terms=Terms(25000, 32000, 500, 120)),

    Listing("portable", Category.KEYBOARD, "Yamaha Portable Keyboard",
            "A portable electronic keyboard with onboard speakers for learning songs and practising chord changes at home.",
            {"type": "Electronic", "speakers": "Built-in", "key_layout": "Piano"},
            ["Yamaha", "keyboard", "practice"], 14500, 5),
    Listing("midi", Category.KEYBOARD, "Akai MPK49 MIDI Controller",
            "Play virtual instruments and tap out drum patterns using a keyboard and pad controller connected to a computer.",
            {"keys": 49, "controls": ["Pads", "Keys", "Faders"], "type": "MIDI controller"},
            ["Akai", "MIDI", "music production"], 16000, 3),
    Listing("accordion", Category.KEYBOARD, "Bellows Piano Accordion",
            "A portable free-reed instrument with piano keys and bass buttons for playing melody and accompaniment together.",
            {"sound_source": "Free reeds", "air_supply": "Bellows", "treble": "Piano keys"},
            ["accordion", "folk", "reeds"], 28500, 2),
    Listing("melodica", Category.KEYBOARD, "Hohner Alto Melodica",
            "A breath-powered keyboard for practising phrasing and playing single-note melodies without electricity.",
            {"range": "Alto", "sound_source": "Free reeds", "power_required": False},
            ["Hohner", "melodica", "portable"], 4250, 5),
    Listing("grand", Category.KEYBOARD, "Steinway & Sons Concert Grand Piano",
            "An acoustic concert grand with a horizontal soundboard and a raised lid for projecting recital performances.",
            {"type": "Acoustic grand", "action": "Hammer", "orientation": "Horizontal"},
            ["Steinway", "grand piano", "concert"], None, terms=Terms(3200000, 4500000, 50000, 180)),
    Listing("digital-piano", Category.KEYBOARD, "Console Digital Piano",
            "A cabinet-style digital piano for a dedicated home practice space, with a music rest and floor pedals.",
            {"type": "Digital", "stand": "Integrated cabinet", "pedals": "Floor mounted"},
            ["digital piano", "home", "keyboard"], 58000, terms=Terms(32000, 43000, 1000, 75)),
    Listing("synth", Category.KEYBOARD, "Moog Minimoog Analog Synthesizer",
            "Shape bass lines and lead sounds with dedicated oscillator and filter controls on a compact keyboard.",
            {"synthesis": "Analogue", "voice_mode": "Monophonic", "control": "Keyboard and knobs"},
            ["Moog", "synthesizer", "analog"], 320000, terms=Terms(165000, 220000, 5000, 135)),

    Listing("saxophone", Category.WIND, "Yamaha Alto Saxophone",
            "An alto saxophone for jazz melodies and concert band parts, with a curved bell and single-reed mouthpiece.",
            {"key": "E-flat", "reed": "Single", "register": "Alto"},
            ["Yamaha", "saxophone", "jazz"], None, terms=Terms(65000, 89000, 1500, 105)),
    Listing("trumpet", Category.WIND, "Yamaha Brass Trumpet",
            "A three-valve trumpet for practising scales, brass ensemble passages and lead lines in a jazz band.",
            {"valves": 3, "valve_type": "Piston", "family": "Brass"},
            ["Yamaha", "trumpet", "brass"], 56000, terms=Terms(31000, 39500, 500, 30)),
    Listing("harmonica", Category.WIND, "Hohner Chromatic Harmonica",
            "A pocket-sized harmonica with a slide for reaching chromatic notes in melodies and jazz standards.",
            {"type": "Chromatic", "slide": True, "sound_source": "Free reeds"},
            ["Hohner", "harmonica", "chromatic"], 7800, 4),
    Listing("clarinet", Category.WIND, "B-flat Concert Clarinet",
            "A single-reed woodwind with a cylindrical bore for sustained lines and agile passages in concert music.",
            {"key": "B-flat", "reed": "Single", "bore": "Cylindrical"},
            ["clarinet", "woodwind", "orchestra"], 23500, 3),
    Listing("horn", Category.WIND, "Orchestral French Horn",
            "A coiled brass horn with rotary valves and a wide bell for orchestral harmonies and brass quintets.",
            {"family": "Brass", "valve_type": "Rotary", "tubing": "Coiled"},
            ["French horn", "brass", "orchestra"], 48500, 2),
    Listing("bansuri", Category.WIND, "Indian Bamboo Bansuri",
            "A side-blown bamboo flute for sustained notes, slides and breath-control exercises in Indian melodies.",
            {"material": "Bamboo", "playing_position": "Transverse", "reed": "None"},
            ["bansuri", "flute", "Indian classical"], 1650, 6),
    Listing("recorder", Category.WIND, "Soprano Recorder in C",
            "A compact duct flute with a thumb hole for introductory music classes and small recorder ensembles.",
            {"register": "Soprano", "key": "C", "airway": "Duct"},
            ["recorder", "beginner", "woodwind"], 1150, 7),
)
