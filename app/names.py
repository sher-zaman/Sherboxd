"""Names of countries and languages as Letterboxd writes them, and the crew groups."""

import re

COUNTRIES = {
    "AD": "Andorra", "AE": "United Arab Emirates", "AF": "Afghanistan", "AG": "Antigua and Barbuda", "AI": "Anguilla", "AL": "Albania",
    "AM": "Armenia", "AN": "Netherlands Antilles", "AO": "Angola", "AQ": "Antarctica", "AR": "Argentina", "AS": "American Samoa", "AT": "Austria",
    "AU": "Australia", "AW": "Aruba", "AZ": "Azerbaijan", "BA": "Bosnia and Herzegovina", "BB": "Barbados", "BD": "Bangladesh", "BE": "Belgium",
    "BF": "Burkina Faso", "BG": "Bulgaria", "BH": "Bahrain", "BI": "Burundi", "BJ": "Benin", "BM": "Bermuda", "BN": "Brunei Darussalam",
    "BO": "Bolivia", "BR": "Brazil", "BS": "Bahamas", "BT": "Bhutan", "BV": "Bouvet Island", "BW": "Botswana", "BY": "Belarus", "BZ": "Belize",
    "CA": "Canada", "CC": "Cocos (Keeling) Islands", "CD": "Democratic Republic of Congo", "CF": "Central African Republic", "CG": "Congo",
    "CH": "Switzerland", "CI": "Côte d'Ivoire", "CK": "Cook Islands", "CL": "Chile", "CM": "Cameroon", "CN": "China", "CO": "Colombia",
    "CR": "Costa Rica", "CS": "Serbia and Montenegro", "CU": "Cuba", "CV": "Cabo Verde", "CX": "Christmas Island", "CY": "Cyprus", "CZ": "Czechia",
    "DE": "Germany", "DJ": "Djibouti", "DK": "Denmark", "DM": "Dominica", "DO": "Dominican Republic", "DZ": "Algeria", "EC": "Ecuador",
    "EE": "Estonia", "EG": "Egypt", "EH": "Western Sahara", "ER": "Eritrea", "ES": "Spain", "ET": "Ethiopia", "FI": "Finland", "FJ": "Fiji",
    "FK": "Falkland Islands", "FM": "Federated States of Micronesia", "FO": "Faroe Islands", "FR": "France", "GA": "Gabon", "GB": "UK",
    "GD": "Grenada", "GE": "Georgia", "GF": "French Guiana", "GH": "Ghana", "GI": "Gibraltar", "GL": "Greenland", "GM": "Gambia", "GN": "Guinea",
    "GP": "Guadeloupe", "GQ": "Equatorial Guinea", "GR": "Greece", "GS": "South Georgia and the South Sandwich Islands", "GT": "Guatemala",
    "GU": "Guam", "GW": "Guinea-Bissau", "GY": "Guyana", "HK": "Hong Kong", "HM": "Heard Island and McDonald Islands", "HN": "Honduras",
    "HR": "Croatia", "HT": "Haiti", "HU": "Hungary", "ID": "Indonesia", "IE": "Ireland", "IL": "Israel", "IN": "India",
    "IO": "British Indian Ocean Territory", "IQ": "Iraq", "IR": "Iran", "IS": "Iceland", "IT": "Italy", "JM": "Jamaica", "JO": "Jordan",
    "JP": "Japan", "KE": "Kenya", "KG": "Kyrgyzstan", "KH": "Cambodia", "KI": "Kiribati", "KM": "Comoros", "KN": "Saint Kitts and Nevis",
    "KP": "North Korea", "KR": "South Korea", "KW": "Kuwait", "KY": "Cayman Islands", "KZ": "Kazakhstan", "LA": "Laos", "LB": "Lebanon",
    "LC": "Saint Lucia", "LI": "Liechtenstein", "LK": "Sri Lanka", "LR": "Liberia", "LS": "Lesotho", "LT": "Lithuania", "LU": "Luxembourg",
    "LV": "Latvia", "LY": "Libya", "MA": "Morocco", "MC": "Monaco", "MD": "Moldova", "ME": "Montenegro", "MG": "Madagascar",
    "MH": "Marshall Islands", "MK": "North Macedonia", "ML": "Mali", "MM": "Myanmar", "MN": "Mongolia", "MO": "Macao",
    "MP": "Northern Mariana Islands", "MQ": "Martinique", "MR": "Mauritania", "MS": "Montserrat", "MT": "Malta", "MU": "Mauritius", "MV": "Maldives",
    "MW": "Malawi", "MX": "Mexico", "MY": "Malaysia", "MZ": "Mozambique", "NA": "Namibia", "NC": "New Caledonia", "NE": "Niger",
    "NF": "Norfolk Island", "NG": "Nigeria", "NI": "Nicaragua", "NL": "Netherlands", "NO": "Norway", "NP": "Nepal", "NR": "Nauru", "NU": "Niue",
    "NZ": "New Zealand", "OM": "Oman", "PA": "Panama", "PE": "Peru", "PF": "French Polynesia", "PG": "Papua New Guinea", "PH": "Philippines",
    "PK": "Pakistan", "PL": "Poland", "PM": "Saint Pierre and Miquelon", "PN": "Pitcairn", "PR": "Puerto Rico", "PS": "State of Palestine",
    "PT": "Portugal", "PW": "Palau", "PY": "Paraguay", "QA": "Qatar", "RE": "Réunion", "RO": "Romania", "RS": "Serbia", "RU": "Russia",
    "RW": "Rwanda", "SA": "Saudi Arabia", "SB": "Solomon Islands", "SC": "Seychelles", "SD": "Sudan", "SE": "Sweden", "SG": "Singapore",
    "SH": "Saint Helena, Ascension and Tristan da Cunha", "SI": "Slovenia", "SJ": "Svalbard and Jan Mayen", "SK": "Slovakia", "SL": "Sierra Leone",
    "SM": "San Marino", "SN": "Senegal", "SO": "Somalia", "SR": "Suriname", "SS": "South Sudan", "ST": "Sao Tome and Principe", "SU": "USSR",
    "SV": "El Salvador", "SY": "Syria", "SZ": "Eswatini", "TC": "Turks and Caicos Islands", "TD": "Chad", "TF": "French Southern Territories",
    "TG": "Togo", "TH": "Thailand", "TJ": "Tajikistan", "TK": "Tokelau", "TL": "Timor-Leste", "TM": "Turkmenistan", "TN": "Tunisia", "TO": "Tonga",
    "TR": "Turkey", "TT": "Trinidad and Tobago", "TV": "Tuvalu", "TW": "Taiwan", "TZ": "Tanzania", "UA": "Ukraine", "UG": "Uganda",
    "UM": "United States Minor Outlying Islands", "US": "USA", "UY": "Uruguay", "UZ": "Uzbekistan", "VA": "Vatican City",
    "VC": "Saint Vincent and the Grenadines", "VE": "Venezuela", "VG": "British Virgin Islands", "VI": "US Virgin Islands", "VN": "Vietnam",
    "VU": "Vanuatu", "WF": "Wallis and Futuna", "WS": "Samoa", "XC": "Czechoslovakia", "XG": "East Germany", "XK": "Kosovo", "YE": "Yemen",
    "YT": "Mayotte", "YU": "Yugoslavia", "ZA": "South Africa", "ZM": "Zambia", "ZW": "Zimbabwe",
}

# Old countries are drawn on the map as the ones that are there now.
ON_MAP = {"SU": ["RU"], "XC": ["CZ", "SK"], "XG": ["DE"], "YU": ["RS"], "CS": ["RS", "ME"], "AN": ["CW"]}

LANGUAGES = {
    "xx": "No spoken language", "en": "English", "fr": "French", "es": "Spanish", "ja": "Japanese", "de": "German", "it": "Italian",
    "pt": "Portuguese", "zh": "Chinese", "cn": "Cantonese", "ru": "Russian", "hi": "Hindi", "ar": "Arabic", "ko": "Korean", "tl": "Tagalog",
    "id": "Indonesian", "tr": "Turkish", "sv": "Swedish", "ta": "Tamil", "pl": "Polish", "ml": "Malayalam", "nl": "Dutch", "da": "Danish",
    "te": "Telugu", "fa": "Persian (Farsi)", "no": "Norwegian", "nb": "Norwegian", "nn": "Norwegian", "hu": "Hungarian", "he": "Hebrew",
    "th": "Thai", "cs": "Czech", "el": "Greek", "fi": "Finnish", "ro": "Romanian", "mo": "Moldavian", "bn": "Bengali", "la": "Latin",
    "uk": "Ukrainian", "sr": "Serbian", "vi": "Vietnamese", "ca": "Catalan", "ms": "Malay", "ur": "Urdu", "is": "Icelandic", "jv": "Javanese",
    "kn": "Kannada", "hr": "Croatian", "ka": "Georgian", "mr": "Marathi", "sh": "Serbo-Croatian", "yi": "Yiddish", "et": "Estonian",
    "bg": "Bulgarian", "sk": "Slovak", "pa": "Punjabi", "af": "Afrikaans", "ku": "Kurdish", "sw": "Swahili", "ga": "Irish", "bs": "Bosnian",
    "lt": "Lithuanian", "sq": "Albanian", "lv": "Latvian", "wo": "Wolof", "hy": "Armenian", "kk": "Kazakh", "eu": "Basque", "gl": "Galician",
    "sl": "Slovenian", "ne": "Nepali", "cy": "Welsh", "zu": "Zulu", "mn": "Mongolian", "qu": "Quechua", "ht": "Haitian", "km": "Khmer",
    "mi": "Maori", "bo": "Tibetan", "az": "Azerbaijani", "gu": "Gujarati", "su": "Sundanese", "mk": "Macedonian", "my": "Burmese",
    "xh": "Xhosa", "gn": "Guarani", "yo": "Yoruba", "iu": "Inuktitut", "ps": "Pashto", "gd": "Scottish Gaelic", "so": "Somali", "cr": "Cree",
    "ln": "Lingala", "bm": "Bambara", "si": "Sinhala", "am": "Amharic", "nv": "Navajo", "ha": "Hausa", "se": "Northern Sami", "ig": "Igbo",
    "ff": "Fulah", "ky": "Kyrgyz", "sa": "Sanskrit", "lo": "Lao", "st": "Sotho", "sm": "Samoan", "ce": "Chechen", "be": "Belarusian",
    "uz": "Uzbek", "eo": "Esperanto", "kl": "Kalaallisut", "oc": "Occitan", "dz": "Dzongkha", "ay": "Aymara", "rw": "Kinyarwanda",
    "ak": "Akan", "lb": "Luxembourgish", "mt": "Maltese", "or": "Oriya", "tg": "Tajik", "tk": "Turkmen", "tt": "Tatar", "ti": "Tigrinya",
    "ny": "Chichewa", "co": "Corsican", "fo": "Faroese", "to": "Tonga", "as": "Assamese", "ks": "Kashmiri", "tn": "Tswana", "lg": "Ganda",
    "sn": "Shona", "oj": "Ojibwa", "sc": "Sardinian", "tw": "Twi", "mg": "Malagasy", "ki": "Kikuyu", "sg": "Sango", "ty": "Tahitian",
    "ee": "Ewe", "ab": "Abkhazian", "br": "Breton", "ug": "Uighur", "ik": "Inupiaq", "kw": "Cornish", "aa": "Afar", "av": "Avaric",
    "om": "Oromo", "fy": "Frisian", "an": "Aragonese", "bi": "Bislama", "mh": "Marshallese", "ts": "Tsonga",
}
LANGUAGE_LINKS = {"fa": "persianfarsi", "el": "greekmodern", "he": "hebrewmodern", "pa": "panjabipunjabi"}

# TMDB uses other genre names for series.
TV_GENRES = {"Action & Adventure": ["Action", "Adventure"], "Sci-Fi & Fantasy": ["Science Fiction", "Fantasy"], "War & Politics": ["War"], "Kids": ["Family"]}
SHORT_GENRES = {"Science Fiction": "Sci Fi"}

# (group, name in Letterboxd links, which TMDB jobs belong to it), in the order of the page
_CREW = [
    ("Co-Directors", "co-director", r"co-director"),
    ("Producers", "producer", r"producer|co-producer|produced by"),
    ("Writers", "writer", r"writer|screenplay|co-writer|adaptation|dialogue|teleplay|scenario writer|screenplay by|additional writing|additional dialogue|staff writer"),
    ("Original Writers", "original-writer", r"novel|book|characters|comic book|graphic novel|short story|theatre play|author|original story|original film writer|original series creator|musical|opera|poem|based on.*|original concept|creator|story by.*original"),
    ("Story", "story", r"story|storyline|idea|screenstory|story by"),
    ("Casting", "casting", r"casting|casting director|local casting|location casting|original casting|extras casting|casting associate|casting coordinator"),
    ("Editors", "editor", r"editor|co-editor|film editor|additional editor|additional editing|supervising film editor|supervising editor|archival footage coordinator editor"),
    ("Cinematography", "cinematography", r"director of photography|cinematography|co-director of photography"),
    ("Asst. Directors", "assistant-director", r"(first |second |third |second second |key |additional |additional first |additional second |additional third |co-)?assistant director.*|crowd assistant director"),
    ("Add. Directing", "additional-directing", r"second unit director|action director|additional directing|additional director|insert unit director|battle director|sequence supervisor|stage director|special guest director"),
    ("Exec. Producers", "executive-producer", r"(co-)?executive producer|supervising executive producer"),
    ("Lighting", "lighting", r"gaffer|best boy electric(ian)?|chief lighting technician|(assistant )?(chief )?lighting (technician|supervisor|artist|director|design|designer|coordinator|manager|camera|programmer|production assistant)|rigging gaffer|electrician|directing lighting artist|master lighting artist|lead lighting artist|assistant gaffer|underwater gaffer|genetator operator|generator operator"),
    ("Camera Operators", "camera-operator", r"(\"?[a-e]\"? )?camera operator|steadicam operator|additional camera|aerial camera|underwater camera|ultimate arm operator|camera"),
    ("Add. Photography", "additional-photography", r"(second|third|additional) unit (director of photography|cinematographer)|additional (director of )?photography|(aerial|underwater) (director of photography)|underwater photography|additional cinematography"),
    ("Production Design", "production-design", r"production design|production designer|co-production design"),
    ("Art Direction", "art-direction", r"(supervising |assistant |senior |lead |vfx |co-)?art direct(ion|or).*|art designer"),
    ("Set Decoration", "set-decoration", r"set decoration|set decorator|(lead |on set |key )?set dresser|assistant set (decoration|decorator)|set decoration buyer|(set )?dressing.*"),
    ("Special Effects", "special-effects", r"(special effects|sfx|physical effects|mechanical effects|pyrotechni)(?!.*make).*|creature (effects|design|technical director).*|animatronic.*|assistant special effects.*"),
    ("Visual Effects", "visual-effects", r"(senior |associate |additional |co-|executive )?(visual effects|vfx).*|(digital|2d|3d|cg|cgi|lead|senior) (composit|supervis|sequence|effects|artist).*|compositing.*|matte painter|rotoscoping artist|modeling|animation supervisor"),
    ("Title Design", "title-design", r"(main )?title (designer|graphics|illustration|animation|design)|end title.*"),
    ("Stunts", "stunts", r"(utility |head |assistant |supervising |additional )?stunts?( coordinator| double| driver| producer| rigger| consultant)?|fight choreograph(er|y)|stunts coordinator|martial arts choreographer|sword master|wire (work|rigger)"),
    ("Choreography", "choreography", r"(assistant |associate |supervising )?choreograph(er|y)|dance (instructor|choreographer)"),
    ("Composers", "composer", r"original music composer|composer|music|main title theme composer|additional music|music by|co-composer|musician composer"),
    ("Songs", "songs", r"songs?|lyricist|theme song performance|vocals|singer|song performer|additional soundtrack|lyrics"),
    ("Sound", "sound", r"(supervising |assistant |additional |first assistant |second assistant |lead |co-supervising )?(sound|foley|dialogue|adr|boom operator|re-recording|production sound|digital foley|loop group|dolby).*|utility sound|cableman"),
    ("Costume Design", "costume-design", r"(co-|assistant |additional )?costume design(er)?|costume supervisor|costumer|set costumer|key costumer"),
    ("Makeup", "makeup", r"(?!.*hair design)(key |assistant |additional |special effects |special |prosthetic |lead |chief |supervising |co-)?(makeup|make-up|prosthetic).*|dental (technician|prosthetics).*|special effects makeup.*|prosthetics.*|contact lens.*"),
    ("Hairstyling", "hairstyling", r"(key |assistant |additional |lead |chief |supervising )?(hair).*|wig.*|barber"),
]
CREW = [(title, link, re.compile(rf"^(?:{jobs})$", re.I)) for title, link, jobs in _CREW]
_known = {}


def crew_groups(job, department):
    """The groups one TMDB job counts for. Most jobs have one, many have none."""
    key = (job, department)
    if key not in _known:
        groups = []
        for title, _, pattern in CREW:
            if pattern.match(job):
                if title == "Songs" and job.lower() == "music":
                    continue
                if title == "Composers" and department not in ("Sound", "Crew", "Production", "Writing"):
                    continue
                if title == "Sound" and re.match(r"(?i)dialogue( coach|$)", job):
                    continue
                if title == "Writers" and department not in ("Writing", ""):
                    continue
                groups.append(title)
                break
        _known[key] = groups
    return _known[key]
