"""What composed puzzles are about: for each theme, the cards each side may hold and where, as data for `compose`.

A slot is (zone, how many at least, at most, the pool drawn from). A pool names cards; one written with "|" carries Forge's
modifiers for the zone ("Hill Giant|Tapped"). Nothing here says how a puzzle is won: the search finds that, or that it is not.
"""

from __future__ import annotations

from dataclasses import dataclass

BURN = ["Lightning Bolt", "Lava Spike", "Shock", "Searing Spear", "Skullcrack", "Boros Charm", "Lightning Helix", "Flames of the Blood Hand",
        "Exquisite Firecraft", "Char", "Fireblast", "Magma Jet", "Incinerate", "Sizzle", "Stoke the Flames", "Bump in the Night", "Fiery Temper"]
X_BURN = ["Banefire", "Fireball", "Devil's Play", "Crackle with Power", "Rolling Thunder", "Exsanguinate", "Torment of Hailfire", "Debt to the Deathless"]
HARD_COUNTERS = ["Counterspell", "Mana Drain", "Arcane Denial", "Dissolve", "Absorb", "Undermine", "Delay", "Memory Lapse", "Remand", "Sinister Sabotage"]
SOFT_COUNTERS = ["Negate", "Dispel", "Swan Song", "Spell Pierce", "An Offer You Can't Refuse", "Stubborn Denial", "Miscast", "Mana Leak", "Spell Snare",
                 "Dovin's Veto", "Envelop", "Disdainful Stroke", "Essence Scatter", "Force of Negation", "Pyroblast", "Red Elemental Blast", "Flusterstorm"]
REDIRECT = ["Misdirection", "Deflecting Swat", "Bolt Bend", "Narset's Reversal", "Redirect", "Wild Ricochet", "Ricochet Trap", "Imp's Mischief"]
COPY = ["Twincast", "Fork", "Reverberate", "Increasing Vengeance", "Dualcaster Mage", "Narset's Reversal", "Expansion // Explosion", "Teach by Example"]
SHIELD = ["Silence", "Orim's Chant", "Veil of Summer", "Autumn's Veil", "Grand Abolisher", "Teferi, Time Raveler", "Vexing Shusher", "Conqueror's Flail", "Avoid Fate"]
DISCARD = ["Duress", "Thoughtseize", "Inquisition of Kozilek", "Collective Brutality", "Kitesail Freebooter", "Castigate", "Agonizing Remorse", "Despise"]
REMOVAL = ["Swords to Plowshares", "Path to Exile", "Fatal Push", "Go for the Throat", "Abrade", "Terminate", "Vindicate", "Assassin's Trophy", "Beast Within",
           "Generous Gift", "Anguished Unmaking", "Despark", "Bedevil", "Chaos Warp", "Pongify", "Rapid Hybridization", "Infernal Grasp", "Dismember"]
DISENCHANT = ["Disenchant", "Nature's Claim", "Krosan Grip", "Wear // Tear", "Smash to Smithereens", "Boomerang", "Cyclonic Rift", "Chain of Vapor",
              "Naturalize", "Mortify", "Putrefy", "Return to Nature", "Into the Roil", "Vandalblast", "Return to Dust"]
LOCKS = ["Platinum Angel", "Worship", "Ghostly Prison", "Propaganda", "Leyline of Sanctity", "Ivory Mask", "Fog Bank", "Sphere of Safety", "Phyrexian Unlife",
         "Aegis of the Gods", "Spirit of the Labyrinth", "Grafdigger's Cage", "Cursed Totem", "Damping Matrix", "Urza's Armor", "Circle of Protection: Red",
         "Archangel Avacyn", "Blazing Archon", "Shalai, Voice of Plenty", "Selfless Spirit", "Spirit Link", "Peacekeeper", "Crawlspace", "Eidolon of Rhetoric"]
TUTORS = ["Demonic Tutor", "Vampiric Tutor", "Mystical Tutor", "Enlightened Tutor", "Worldly Tutor", "Personal Tutor", "Diabolic Intent", "Grim Tutor",
          "Merchant Scroll", "Eladamri's Call", "Idyllic Tutor", "Fabricate", "Cruel Tutor", "Solve the Equation", "Dark Petition", "Sylvan Tutor", "Lim-Dûl's Vault"]
CREATURE_TUTORS = ["Chord of Calling", "Green Sun's Zenith", "Finale of Devastation", "Natural Order", "Eldritch Evolution", "Birthing Pod", "Worldly Tutor", "Eladamri's Call"]
REGROWTH = ["Regrowth", "Eternal Witness", "Snapcaster Mage", "Call to Mind", "Noxious Revival", "Archaeomancer", "Recollect", "Mission Briefing", "Torrential Gearhulk",
            "Yawgmoth's Will", "Past in Flames", "Goblin Dark-Dwellers", "Dreadhorde Arcanist", "Sevinne's Reclamation", "Mizzix's Mastery", "Restoration Seminar"]
REANIMATE = ["Reanimate", "Animate Dead", "Exhume", "Necromancy", "Goryo's Vengeance", "Unburial Rites", "Dance of the Dead", "Footsteps of the Goryo",
             "Corpse Dance", "Shallow Grave", "Victimize", "Persist", "Footsteps of the Goryo", "Life // Death"]
FATTIES = ["Craterhoof Behemoth", "Inferno Titan", "Gray Merchant of Asphodel", "Hellkite Charger", "Flametongue Kavu", "Siege-Gang Commander", "Kiki-Jiki, Mirror Breaker",
           "Zealous Conscripts", "Avenger of Zendikar", "Massacre Wurm", "Hellkite Tyrant", "Sheoldred, Whispering One", "Elesh Norn, Grand Cenobite", "Ulamog, the Ceaseless Hunger",
           "Lord of the Void", "Dread Cacodemon", "Bogardan Hellkite", "Terastodon", "Woodfall Primus", "Balefire Dragon", "Anger", "Goblin Bushwhacker", "Shriekmaw", "Kokusho, the Evening Star"]
RITUALS = ["Dark Ritual", "Cabal Ritual", "Rite of Flame", "Seething Song", "Desperate Ritual", "Pyretic Ritual", "Lotus Petal", "Lion's Eye Diamond", "Manamorphose",
           "Jeska's Will", "Mana Geyser", "Culling the Weak", "Mox Opal", "Simian Spirit Guide", "Elvish Spirit Guide", "Chrome Mox"]
STORM = ["Grapeshot", "Tendrils of Agony", "Aetherflux Reservoir", "Guttersnipe", "Electrostatic Field", "Thermo-Alchemist", "Birgi, God of Storytelling", "Aria of Flame", "Ignite Memories"]
CANTRIPS = ["Gitaxian Probe", "Manamorphose", "Brainstorm", "Ponder", "Opt", "Faithless Looting", "Night's Whisper", "Sign in Blood", "Expressive Iteration", "Frantic Search"]
FLING = ["Fling", "Thud", "Goblin Bombardment", "Rite of Consumption", "Rupture", "Kazuul's Fury", "Brion Stoutarm", "Greater Gargadon", "Altar of Dementia", "Soulblast"]
OUTLETS = ["Viscera Seer", "Carrion Feeder", "Goblin Bombardment", "Yahenni, Undying Partisan", "Ashnod's Altar", "Phyrexian Altar", "Altar of Dementia", "Woe Strider", "Bloodthrone Vampire", "Priest of Forgotten Gods"]
DEATH_PAYOFFS = ["Blood Artist", "Zulaport Cutthroat", "Bastion of Remembrance", "Mayhem Devil", "Falkenrath Noble", "Judith, the Scourge Diva", "Syr Konrad, the Grim", "Cruel Celebrant", "Pitiless Plunderer", "Vindictive Vampire"]
FODDER = ["Bloodghast", "Gravecrawler", "Reassembling Skeleton", "Hangarback Walker", "Doomed Traveler", "Murderous Redcap", "Kitchen Finks", "Geralf's Messenger", "Young Wolf", "Mogg War Marshal", "Goblin Instigator", "Hunted Witness"]
STEAL = ["Act of Treason", "Threaten", "Zealous Conscripts", "Kari Zev's Expertise", "Mark of Mutiny", "Claim the Firstborn", "Traitorous Blood", "Conquering Manticore", "Hijack", "Besmirch", "Act of Aggression"]
PUMP = ["Giant Growth", "Become Immense", "Might of Old Krosa", "Mutagenic Growth", "Temur Battle Rage", "Berserk", "Assault Strobe", "Invigorate", "Rancor", "Colossus Hammer",
        "Embercleave", "Brute Force", "Titan's Strength", "Uncaged Fury", "Double Cleave", "Groundswell", "Vines of Vastwood", "Blossoming Defense", "Atarka's Command", "Boros Charm"]
ATTACKERS = ["Goblin Guide", "Monastery Swiftspear", "Hellrider", "Hero of Bladehold", "Kari Zev, Skyship Raider", "Adanto Vanguard", "Signal Pest", "Vault Skirge", "Fabled Hero",
             "Kiln Fiend", "Soul-Scar Mage", "Bomat Courier", "Rhys the Redeemed", "Questing Beast", "Hazoret the Fervent", "Glorybringer", "Baneslayer Angel", "Prophetic Flamespeaker",
             "Zurgo Bellstriker", "Legion Loyalist", "Markov Blademaster", "Brimaz, King of Oreskos", "Goblin Piledriver", "Mirran Crusader", "Phyrexian Crusader", "Swiftblade Vindicator"]
BLOCKERS = ["Wall of Omens", "Sylvan Caryatid", "Baleful Strix", "Wall of Roots", "Vampire Nighthawk", "Kitchen Finks", "Deathrite Shaman", "Hill Giant", "Courser of Kruphix",
            "Thragtusk", "Restoration Angel", "Augur of Bolas", "Spellskite", "Fog Bank", "Wurmcoil Engine", "Serra Angel", "Typhoid Rats", "Selfless Spirit", "Mother of Runes", "Ohran Frostfang"]
TRICKS = ["Swords to Plowshares", "Lightning Bolt", "Fatal Push", "Settle the Wreckage", "Fog", "Holy Day", "Moment's Peace", "Lightning Helix", "Healing Salve", "Unsummon", "Vapor Snag",
          "Heroic Intervention", "Brave the Elements", "Gods Willing", "Condemn", "Snakeskin Veil", "Ephemerate", "Abrade", "Cryptic Command", "Archmage's Charm"]
INFECT = ["Glistener Elf", "Blighted Agent", "Inkmoth Nexus", "Phyrexian Crusader", "Plague Stinger", "Ichorclaw Myr", "Necropede", "Skithiryx, the Blight Dragon", "Tainted Strike", "Triumph of the Hordes", "Grafted Exoskeleton"]
PROLIFERATE = ["Contagion Clasp", "Volt Charge", "Tezzeret's Gambit", "Steady Progress", "Thrummingbird", "Contentious Plan", "Karn's Bastion", "Flux Channeler", "Whisper of the Dross", "Drown in Ichor", "Infectious Inquiry", "Prologue to Phyresis"]
MILL = ["Glimpse the Unthinkable", "Archive Trap", "Brain Freeze", "Mind Grind", "Traumatize", "Tome Scour", "Breaking // Entering", "Mind Funeral", "Hedron Crab", "Ruin Crab", "Maddening Cacophony", "Fractured Sanity", "Altar of Dementia"]
MAKE_DRAW = ["Vision Skeins", "Prosperity", "Stroke of Genius", "Blue Sun's Zenith", "Sign in Blood", "Words of Wisdom", "Skyscribing", "Geth's Grimoire", "Windfall", "Whispering Madness", "Jace Beleren", "Minds Aglow", "Pull from Tomorrow"]
ORACLES = ["Thassa's Oracle", "Laboratory Maniac", "Jace, Wielder of Mysteries", "Demonic Consultation", "Tainted Pact", "Hermit Druid", "Paradigm Shift", "Leveler", "Divining Witch", "Mirror of Fate", "Gitaxian Probe", "Think Twice"]
ENGINES = ["Aetherflux Reservoir", "Sanguine Bond", "Exquisite Blood", "Vito, Thorn of the Dusk Rose", "Marauding Blight-Priest", "Heliod, Sun-Crowned", "Walking Ballista", "Soul Warden", "Archangel of Thune", "Spike Feeder", "Triskelion", "Mikaeus, the Unhallowed", "Devoted Druid", "Vizier of Remedies", "Epicure of Blood", "Karlov of the Ghost Council"]
GAIN = ["Lightning Helix", "Healing Salve", "Kitchen Finks", "Gray Merchant of Asphodel", "Vampire Nighthawk", "Timely Reinforcements", "Vampiric Link", "Sorin Markov", "Exsanguinate", "Cruel Ultimatum", "Rhox Faithmender", "Swords to Plowshares", "Soul's Fire"]
FLICKER = ["Ephemerate", "Cloudshift", "Restoration Angel", "Felidar Guardian", "Flickerwisp", "Momentary Blink", "Displacer Kitten", "Soulherder", "Eldrazi Displacer", "Ghostly Flicker", "Essence Flux"]
ENTERS = ["Flametongue Kavu", "Siege-Gang Commander", "Gray Merchant of Asphodel", "Inferno Titan", "Purphoros, God of the Forge", "Skirk Prospector", "Goblin Bushwhacker", "Reflector Mage", "Venser, Shaper Savant", "Skyclave Apparition", "Thragtusk", "Murderous Redcap", "Pia and Kiran Nalaar", "Solitude", "Fury", "Mulldrifter", "Snapcaster Mage", "Acidic Slime"]
CLONES = ["Phantasmal Image", "Clone", "Phyrexian Metamorph", "Cackling Counterpart", "Heat Shimmer", "Twinflame", "Kiki-Jiki, Mirror Breaker", "Splinter Twin", "Quasiduplicate", "Mirage Mirror", "Glasspool Mimic", "Spark Double", "Flameshadow Conjuring", "Molten Duplication"]
COMBATS = ["Relentless Assault", "Seize the Day", "Aggravated Assault", "Combat Celebrant", "World at War", "Savage Beating", "Aurelia, the Warleader", "Hellkite Charger", "Waves of Aggression", "Moraug, Fury of Akoum", "Port Razer", "Scourge of the Throne", "Fury of the Horde"]
WALKERS = ["Chandra, Torch of Defiance", "Sorin Markov", "Liliana, the Last Hope", "Ral Zarek", "Koth of the Hammer", "Garruk Wildspeaker", "Elspeth, Knight-Errant", "Jace, the Mind Sculptor", "Vraska, Relic Seeker", "Sarkhan, the Dragonspeaker", "Ajani Vengeant", "Nahiri, the Harbinger", "Domri Rade", "Tezzeret, Agent of Bolas", "Xenagos, the Reveler", "Liliana of the Veil"]
WALKER_HELP = ["The Chain Veil", "Doubling Season", "Teferi, Temporal Archmage", "Contentious Plan", "Oath of Teferi", "Rings of Brighthearth", "Volt Charge", "Deploy the Gatewatch", "Flux Channeler"]
LAND_TRICKS = ["Kessig Wolf Run", "Inkmoth Nexus", "Mutavault", "Rogue's Passage", "Slayers' Stronghold", "Hall of the Bandit Lord", "Gaea's Cradle", "Cabal Coffers", "Shivan Gorge", "Barbarian Ring", "Den of the Bugbear", "Raging Ravine", "Blighted Fen", "Sejiri Steppe", "Bojuka Bog", "Valakut, the Molten Pinnacle", "Treetop Village", "Hanweir Battlements"]
LAND_TUTORS = ["Crop Rotation", "Expedition Map", "Sylvan Scrying", "Scapeshift", "Primeval Titan", "Knight of the Reliquary", "Tolaria West", "Elvish Reclaimer", "Harrow", "Reap and Sow", "Hour of Promise"]
STIFLE = ["Stifle", "Trickbind", "Disallow", "Voidslime", "Tale's End", "Consign to Memory", "Repudiate // Replicate", "Nimble Obstructionist", "Azorius Guildmage"]
FREE = ["Fury", "Solitude", "Force of Will", "Snuff Out", "Gush", "Fireblast", "Gut Shot", "Dismember", "Mutagenic Growth", "Mental Misstep", "Force of Vigor", "Deadly Rollick", "Deflecting Swat", "Fierce Guardianship", "Obscuring Haze", "Pact of Negation", "Slaughter Pact", "Commandeer"]
FOGS = ["Fog", "Holy Day", "Moment's Peace", "Constant Mists", "Spore Frog", "Kami of False Hope", "Teferi's Protection", "Settle the Wreckage", "Aetherize", "Comeuppance", "Arachnogenesis", "Inkshield", "Batwing Brume"]
WIPES = ["Wrath of God", "Toxic Deluge", "Fire Covenant", "Blasphemous Act", "Anger of the Gods", "Pyrokinesis", "Rout", "Electrickery", "Volcanic Fallout", "Massacre Girl", "Languish", "Crux of Fate", "Whipflare", "Sudden Spoiling"]
JUNK = ["Birds of Paradise|Tapped", "Llanowar Elves|Tapped", "Mind Stone|Tapped", "Rhystic Study", "Sylvan Library", "Esper Sentinel|Tapped", "Smothering Tithe", "Mystic Remora",
        "Fellwar Stone|Tapped", "Chromatic Lantern|Tapped", "Phyrexian Arena", "Beast Whisperer|Tapped", "Guardian Project", "Skullclamp", "Lightning Greaves"]


@dataclass(frozen=True)
class Theme:
    """A kind of puzzle. `tight` is what is turned up until the win only just exists: a side's life, library or poison."""

    name: str
    colors: str
    mine: tuple[tuple[str, int, int, list[str]], ...]
    theirs: tuple[tuple[str, int, int, list[str]], ...] = ()
    lands: tuple[int, int] = (3, 6)
    their_colors: str = "U"
    their_lands: tuple[int, int] = (0, 3)  # untapped
    opponents: tuple[int, int] = (1, 1)
    tight: str = "life"
    span: tuple[int, int] = (1, 20)
    goal: str = "win"
    key: int = 0  # which of `mine` holds the cards the puzzle is about: its solution has to use one


THEMES = [
    Theme("counter war", "UR", (("hand", 2, 3, BURN + X_BURN), ("hand", 1, 3, HARD_COUNTERS + SOFT_COUNTERS)),
          (("hand", 2, 3, HARD_COUNTERS + SOFT_COUNTERS),), (4, 7), "U", (2, 4), key=1),
    Theme("shield the spell", "WUBRG", (("hand", 1, 2, BURN + X_BURN), ("hand", 1, 2, SHIELD), ("hand", 1, 1, SOFT_COUNTERS), ("battlefield", 0, 1, ATTACKERS)),
          (("hand", 2, 2, HARD_COUNTERS + SOFT_COUNTERS), ("battlefield", 0, 1, BLOCKERS)), (4, 6), "U", (2, 4), key=1),
    Theme("take the right card", "BR", (("hand", 1, 2, DISCARD), ("hand", 2, 3, BURN + X_BURN), ("battlefield", 0, 1, ATTACKERS)),
          (("hand", 2, 4, HARD_COUNTERS + SOFT_COUNTERS + TRICKS), ("battlefield", 0, 1, BLOCKERS)), (3, 6), "WU", (1, 3)),
    Theme("remove the right piece", "WRG", (("hand", 1, 2, REMOVAL + DISENCHANT), ("hand", 1, 2, BURN + PUMP), ("battlefield", 1, 3, ATTACKERS)),
          (("battlefield", 1, 2, LOCKS), ("battlefield", 1, 2, BLOCKERS), ("hand", 0, 1, TRICKS)), (3, 6), "WG", (0, 2)),
    Theme("the right tutor target", "UBR", (("hand", 1, 2, TUTORS), ("hand", 0, 2, RITUALS + BURN), ("library", 6, 9, BURN + X_BURN + STORM + REANIMATE + COPY + STEAL + DISCARD),
          ("battlefield", 0, 2, ATTACKERS), ("graveyard", 1, 3, FATTIES)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 1, SOFT_COUNTERS + TRICKS)), (4, 7), "U", (0, 2)),
    Theme("fetch a creature", "GWU", (("hand", 1, 2, CREATURE_TUTORS), ("battlefield", 2, 3, FODDER + ATTACKERS), ("library", 6, 9, FATTIES + ENTERS + ATTACKERS), ("hand", 0, 1, FLICKER + PUMP)),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "W", (0, 2)),
    Theme("out of the graveyard", "URB", (("hand", 1, 2, REGROWTH), ("graveyard", 5, 8, BURN + X_BURN + RITUALS + COPY + DISCARD + SOFT_COUNTERS), ("hand", 0, 2, BURN + RITUALS)),
          (("hand", 0, 2, SOFT_COUNTERS + HARD_COUNTERS), ("battlefield", 0, 1, BLOCKERS)), (4, 8), "U", (0, 3)),
    Theme("which one to raise", "BRG", (("hand", 1, 2, REANIMATE), ("graveyard", 4, 7, FATTIES), ("battlefield", 1, 2, ATTACKERS + OUTLETS), ("hand", 0, 1, FLING + PUMP + STEAL)),
          (("battlefield", 1, 3, BLOCKERS), ("graveyard", 0, 2, FATTIES), ("hand", 0, 1, TRICKS)), (3, 6), "W", (0, 2)),
    Theme("copy on the stack", "UR", (("hand", 1, 2, COPY), ("hand", 1, 2, BURN + X_BURN), ("hand", 0, 1, SOFT_COUNTERS + REDIRECT)),
          (("hand", 1, 2, BURN + HARD_COUNTERS + SOFT_COUNTERS),), (4, 7), "UR", (1, 3)),
    Theme("turn it around", "UR", (("hand", 1, 2, REDIRECT + COPY), ("hand", 1, 2, BURN + STIFLE), ("battlefield", 0, 1, ATTACKERS)),
          (("hand", 1, 3, BURN + SOFT_COUNTERS + TRICKS), ("battlefield", 0, 1, BLOCKERS)), (3, 6), "UR", (1, 3)),
    Theme("rituals and storm", "BR", (("hand", 1, 2, STORM), ("hand", 3, 5, RITUALS + CANTRIPS), ("library", 3, 5, BURN + RITUALS)),
          (("hand", 0, 1, SOFT_COUNTERS),), (2, 4), "U", (0, 2)),
    Theme("throw it", "RBG", (("hand", 1, 2, FLING), ("hand", 1, 2, PUMP + STEAL), ("battlefield", 1, 3, ATTACKERS)),
          (("battlefield", 1, 3, BLOCKERS + FATTIES), ("hand", 1, 2, TRICKS)), (3, 6), "WU", (1, 2)),
    Theme("death by sacrifice", "BRW", (("battlefield", 1, 1, OUTLETS), ("battlefield", 1, 2, DEATH_PAYOFFS), ("battlefield", 2, 4, FODDER), ("hand", 1, 2, FODDER + REANIMATE + FLING)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 2, TRICKS)), (2, 5), "WR", (0, 2)),
    Theme("borrow and give back", "BR", (("hand", 1, 2, STEAL), ("battlefield", 1, 2, OUTLETS + ATTACKERS), ("hand", 1, 1, FLING + COMBATS + PUMP)),
          (("battlefield", 2, 3, FATTIES + BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WU", (0, 2)),
    Theme("tricks in combat", "RWG", (("hand", 2, 3, PUMP), ("battlefield", 2, 3, ATTACKERS)),
          (("battlefield", 2, 3, BLOCKERS), ("hand", 1, 2, TRICKS)), (2, 5), "WR", (1, 2)),
    Theme("poison", "UGB", (("battlefield", 1, 2, INFECT), ("hand", 2, 3, PUMP + PROLIFERATE)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 2, TRICKS)), (3, 6), "WR", (0, 2), tight="poison", span=(0, 9)),
    Theme("an empty library", "UB", (("hand", 1, 3, MILL), ("hand", 1, 2, MAKE_DRAW), ("hand", 0, 1, COPY + SOFT_COUNTERS)),
          (("hand", 0, 2, SOFT_COUNTERS + HARD_COUNTERS),), (4, 7), "U", (0, 3), tight="library", span=(2, 25)),
    Theme("the oracle", "UBG", (("hand", 2, 3, ORACLES), ("hand", 1, 2, SOFT_COUNTERS + SHIELD), ("library", 3, 6, CANTRIPS + BURN)),
          (("hand", 1, 2, HARD_COUNTERS + STIFLE + TRICKS),), (4, 7), "UW", (1, 3), tight="lands", span=(2, 8)),
    Theme("gain and drain", "WBG", (("battlefield", 1, 2, ENGINES), ("hand", 1, 2, ENGINES + GAIN), ("battlefield", 0, 2, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 2, TRICKS)), (4, 7), "WR", (0, 2), span=(4, 40)),
    Theme("in and out", "WUR", (("hand", 1, 2, FLICKER), ("hand", 1, 1, ENTERS), ("battlefield", 1, 3, ENTERS + ATTACKERS)),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WR", (0, 2)),
    Theme("copies of creatures", "URB", (("hand", 1, 2, CLONES), ("battlefield", 1, 3, ENTERS + ATTACKERS + FATTIES), ("hand", 0, 1, FLING + BURN)),
          (("battlefield", 1, 3, FATTIES + BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WU", (0, 2)),
    Theme("another combat", "RWB", (("hand", 1, 2, COMBATS), ("battlefield", 2, 3, ATTACKERS), ("hand", 0, 2, PUMP + REMOVAL)),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 8), "WG", (0, 2), span=(4, 40)),
    Theme("planeswalkers", "RBG", (("battlefield", 1, 2, [f"{w}|Counters:LOYALTY=5" for w in WALKERS]), ("hand", 1, 2, WALKERS + WALKER_HELP + BURN), ("battlefield", 0, 1, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WU", (0, 2)),
    Theme("lands that win", "RGB", (("hand", 1, 2, LAND_TUTORS), ("battlefield", 1, 2, LAND_TRICKS), ("library", 5, 8, LAND_TRICKS), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WU", (0, 2)),
    Theme("stop the trigger", "UBW", (("hand", 1, 2, STIFLE + SOFT_COUNTERS), ("hand", 1, 2, FATTIES + REANIMATE + BURN), ("graveyard", 2, 4, FATTIES), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 2, LOCKS + BLOCKERS), ("hand", 1, 2, TRICKS)), (4, 7), "WU", (1, 3)),
    Theme("for free", "URB", (("hand", 3, 5, FREE), ("hand", 1, 2, BURN), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 1, 2, SOFT_COUNTERS + TRICKS)), (1, 4), "UW", (1, 2)),
    Theme("three at the table", "BRW", (("hand", 2, 3, X_BURN + BURN + DEATH_PAYOFFS), ("battlefield", 1, 3, ATTACKERS + DEATH_PAYOFFS), ("hand", 0, 1, SHIELD + DISCARD)),
          (("hand", 0, 1, SOFT_COUNTERS + TRICKS), ("battlefield", 0, 1, BLOCKERS)), (5, 8), "UW", (0, 2), opponents=(2, 3), span=(1, 14)),
    Theme("live through their turn", "WUG", (("hand", 2, 3, FOGS + HARD_COUNTERS + SOFT_COUNTERS + REMOVAL + TRICKS), ("battlefield", 1, 2, BLOCKERS)),
          (("hand", 1, 2, PUMP + BURN), ("hand", 0, 1, SOFT_COUNTERS), ("battlefield", 1, 2, ATTACKERS)), (2, 5), "URG", (3, 5), tight="my life", span=(1, 20), goal="survive"),
    Theme("break up the combo", "UBW", (("hand", 2, 3, STIFLE + HARD_COUNTERS + SOFT_COUNTERS + REMOVAL + DISCARD), ("battlefield", 0, 1, BLOCKERS)),
          (("hand", 2, 3, ORACLES + ENGINES + X_BURN + BURN), ("hand", 1, 2, SOFT_COUNTERS), ("battlefield", 0, 2, ENGINES)), (3, 5), "UB", (4, 6), tight="my life", span=(1, 20), goal="survive"),
    Theme("wipe the board first", "RBW", (("hand", 1, 1, WIPES), ("hand", 1, 2, BURN + PUMP + REANIMATE), ("battlefield", 2, 3, ATTACKERS + FODDER), ("graveyard", 1, 3, FATTIES)),
          (("battlefield", 2, 4, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WG", (0, 2)),
]
