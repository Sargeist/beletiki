"""Распознавание страны/города из текста пользователя.

Понимает русский (в любом падеже), английский, словацкий и IATA/ISO-коды:
"Испания", "в Испанию", "Spain", "ES" -> ("country", "ES", "Испания")
"Барселона", "в Барселону", "BCN"     -> ("city", "BCN", "Барселона")
"""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
from pathlib import Path
from typing import Iterable, Literal, NamedTuple

import httpx

import config

Kind = Literal["country", "city"]


class Place(NamedTuple):
    kind: Kind
    code: str          # ISO-2 для страны, IATA-код города для города
    name: str          # человекочитаемое имя (русское)
    country_code: str  # ISO-2 страны (для города — его страна)


# ---------------------------------------------------------------------------
# Страны: код | им.падеж | вин.падеж | english
# ---------------------------------------------------------------------------
_COUNTRIES_RAW = """
AD|Андорра|Андорру|Andorra
AE|ОАЭ|ОАЭ|United Arab Emirates
AF|Афганистан|Афганистан|Afghanistan
AG|Антигуа и Барбуда|Антигуа и Барбуду|Antigua and Barbuda
AL|Албания|Албанию|Albania
AM|Армения|Армению|Armenia
AO|Ангола|Анголу|Angola
AR|Аргентина|Аргентину|Argentina
AT|Австрия|Австрию|Austria
AU|Австралия|Австралию|Australia
AW|Аруба|Арубу|Aruba
AZ|Азербайджан|Азербайджан|Azerbaijan
BA|Босния и Герцеговина|Боснию и Герцеговину|Bosnia and Herzegovina
BB|Барбадос|Барбадос|Barbados
BD|Бангладеш|Бангладеш|Bangladesh
BE|Бельгия|Бельгию|Belgium
BF|Буркина-Фасо|Буркина-Фасо|Burkina Faso
BG|Болгария|Болгарию|Bulgaria
BH|Бахрейн|Бахрейн|Bahrain
BI|Бурунди|Бурунди|Burundi
BJ|Бенин|Бенин|Benin
BM|Бермуды|Бермуды|Bermuda
BN|Бруней|Бруней|Brunei
BO|Боливия|Боливию|Bolivia
BR|Бразилия|Бразилию|Brazil
BS|Багамы|Багамы|Bahamas
BT|Бутан|Бутан|Bhutan
BW|Ботсвана|Ботсвану|Botswana
BY|Беларусь|Беларусь|Belarus
BZ|Белиз|Белиз|Belize
CA|Канада|Канаду|Canada
CD|ДРК|ДРК|Democratic Republic of the Congo
CF|ЦАР|ЦАР|Central African Republic
CG|Конго|Конго|Republic of the Congo
CH|Швейцария|Швейцарию|Switzerland
CI|Кот-д'Ивуар|Кот-д'Ивуар|Ivory Coast
CL|Чили|Чили|Chile
CM|Камерун|Камерун|Cameroon
CN|Китай|Китай|China
CO|Колумбия|Колумбию|Colombia
CR|Коста-Рика|Коста-Рику|Costa Rica
CU|Куба|Кубу|Cuba
CV|Кабо-Верде|Кабо-Верде|Cape Verde
CW|Кюрасао|Кюрасао|Curacao
CY|Кипр|Кипр|Cyprus
CZ|Чехия|Чехию|Czech Republic
DE|Германия|Германию|Germany
DJ|Джибути|Джибути|Djibouti
DK|Дания|Данию|Denmark
DM|Доминика|Доминику|Dominica
DO|Доминиканская Республика|Доминикану|Dominican Republic
DZ|Алжир|Алжир|Algeria
EC|Эквадор|Эквадор|Ecuador
EE|Эстония|Эстонию|Estonia
EG|Египет|Египет|Egypt
ER|Эритрея|Эритрею|Eritrea
ES|Испания|Испанию|Spain
ET|Эфиопия|Эфиопию|Ethiopia
FI|Финляндия|Финляндию|Finland
FJ|Фиджи|Фиджи|Fiji
FO|Фарерские острова|Фарерские острова|Faroe Islands
FR|Франция|Францию|France
GA|Габон|Габон|Gabon
GB|Великобритания|Великобританию|United Kingdom
GD|Гренада|Гренаду|Grenada
GE|Грузия|Грузию|Georgia
GF|Французская Гвиана|Французскую Гвиану|French Guiana
GH|Гана|Гану|Ghana
GI|Гибралтар|Гибралтар|Gibraltar
GL|Гренландия|Гренландию|Greenland
GM|Гамбия|Гамбию|Gambia
GN|Гвинея|Гвинею|Guinea
GP|Гваделупа|Гваделупу|Guadeloupe
GQ|Экваториальная Гвинея|Экваториальную Гвинею|Equatorial Guinea
GR|Греция|Грецию|Greece
GT|Гватемала|Гватемалу|Guatemala
GU|Гуам|Гуам|Guam
GW|Гвинея-Бисау|Гвинею-Бисау|Guinea-Bissau
GY|Гайана|Гайану|Guyana
HK|Гонконг|Гонконг|Hong Kong
HN|Гондурас|Гондурас|Honduras
HR|Хорватия|Хорватию|Croatia
HT|Гаити|Гаити|Haiti
HU|Венгрия|Венгрию|Hungary
ID|Индонезия|Индонезию|Indonesia
IE|Ирландия|Ирландию|Ireland
IL|Израиль|Израиль|Israel
IM|остров Мэн|остров Мэн|Isle of Man
IN|Индия|Индию|India
IQ|Ирак|Ирак|Iraq
IR|Иран|Иран|Iran
IS|Исландия|Исландию|Iceland
IT|Италия|Италию|Italy
JM|Ямайка|Ямайку|Jamaica
JO|Иордания|Иорданию|Jordan
JP|Япония|Японию|Japan
KE|Кения|Кению|Kenya
KG|Кыргызстан|Кыргызстан|Kyrgyzstan
KH|Камбоджа|Камбоджу|Cambodia
KM|Коморы|Коморы|Comoros
KN|Сент-Китс и Невис|Сент-Китс и Невис|Saint Kitts and Nevis
KP|КНДР|КНДР|North Korea
KR|Южная Корея|Южную Корею|South Korea
KW|Кувейт|Кувейт|Kuwait
KY|Каймановы острова|Каймановы острова|Cayman Islands
KZ|Казахстан|Казахстан|Kazakhstan
LA|Лаос|Лаос|Laos
LB|Ливан|Ливан|Lebanon
LC|Сент-Люсия|Сент-Люсию|Saint Lucia
LI|Лихтенштейн|Лихтенштейн|Liechtenstein
LK|Шри-Ланка|Шри-Ланку|Sri Lanka
LR|Либерия|Либерию|Liberia
LS|Лесото|Лесото|Lesotho
LT|Литва|Литву|Lithuania
LU|Люксембург|Люксембург|Luxembourg
LV|Латвия|Латвию|Latvia
LY|Ливия|Ливию|Libya
MA|Марокко|Марокко|Morocco
MC|Монако|Монако|Monaco
MD|Молдова|Молдову|Moldova
ME|Черногория|Черногорию|Montenegro
MG|Мадагаскар|Мадагаскар|Madagascar
MK|Северная Македония|Северную Македонию|North Macedonia
ML|Мали|Мали|Mali
MM|Мьянма|Мьянму|Myanmar
MN|Монголия|Монголию|Mongolia
MO|Макао|Макао|Macau
MQ|Мартиника|Мартинику|Martinique
MR|Мавритания|Мавританию|Mauritania
MT|Мальта|Мальту|Malta
MU|Маврикий|Маврикий|Mauritius
MV|Мальдивы|Мальдивы|Maldives
MW|Малави|Малави|Malawi
MX|Мексика|Мексику|Mexico
MY|Малайзия|Малайзию|Malaysia
MZ|Мозамбик|Мозамбик|Mozambique
NA|Намибия|Намибию|Namibia
NC|Новая Каледония|Новую Каледонию|New Caledonia
NE|Нигер|Нигер|Niger
NG|Нигерия|Нигерию|Nigeria
NI|Никарагуа|Никарагуа|Nicaragua
NL|Нидерланды|Нидерланды|Netherlands
NO|Норвегия|Норвегию|Norway
NP|Непал|Непал|Nepal
NZ|Новая Зеландия|Новую Зеландию|New Zealand
OM|Оман|Оман|Oman
PA|Панама|Панаму|Panama
PE|Перу|Перу|Peru
PF|Французская Полинезия|Французскую Полинезию|French Polynesia
PG|Папуа — Новая Гвинея|Папуа — Новую Гвинею|Papua New Guinea
PH|Филиппины|Филиппины|Philippines
PK|Пакистан|Пакистан|Pakistan
PL|Польша|Польшу|Poland
PR|Пуэрто-Рико|Пуэрто-Рико|Puerto Rico
PS|Палестина|Палестину|Palestine
PT|Португалия|Португалию|Portugal
PY|Парагвай|Парагвай|Paraguay
QA|Катар|Катар|Qatar
RE|Реюньон|Реюньон|Reunion
RO|Румыния|Румынию|Romania
RS|Сербия|Сербию|Serbia
RU|Россия|Россию|Russia
RW|Руанда|Руанду|Rwanda
SA|Саудовская Аравия|Саудовскую Аравию|Saudi Arabia
SC|Сейшелы|Сейшелы|Seychelles
SD|Судан|Судан|Sudan
SE|Швеция|Швецию|Sweden
SG|Сингапур|Сингапур|Singapore
SI|Словения|Словению|Slovenia
SK|Словакия|Словакию|Slovakia
SL|Сьерра-Леоне|Сьерра-Леоне|Sierra Leone
SM|Сан-Марино|Сан-Марино|San Marino
SN|Сенегал|Сенегал|Senegal
SO|Сомали|Сомали|Somalia
SR|Суринам|Суринам|Suriname
SV|Сальвадор|Сальвадор|El Salvador
SY|Сирия|Сирию|Syria
SZ|Эсватини|Эсватини|Eswatini
TD|Чад|Чад|Chad
TG|Того|Того|Togo
TH|Таиланд|Таиланд|Thailand
TJ|Таджикистан|Таджикистан|Tajikistan
TL|Восточный Тимор|Восточный Тимор|East Timor
TM|Туркменистан|Туркменистан|Turkmenistan
TN|Тунис|Тунис|Tunisia
TR|Турция|Турцию|Turkiye
TT|Тринидад и Тобаго|Тринидад и Тобаго|Trinidad and Tobago
TW|Тайвань|Тайвань|Taiwan
TZ|Танзания|Танзанию|Tanzania
UA|Украина|Украину|Ukraine
UG|Уганда|Уганду|Uganda
US|США|США|United States
UY|Уругвай|Уругвай|Uruguay
UZ|Узбекистан|Узбекистан|Uzbekistan
VA|Ватикан|Ватикан|Vatican City
VE|Венесуэла|Венесуэлу|Venezuela
VN|Вьетнам|Вьетнам|Vietnam
XK|Косово|Косово|Kosovo
YE|Йемен|Йемен|Yemen
ZA|ЮАР|ЮАР|South Africa
ZM|Замбия|Замбию|Zambia
ZW|Зимбабве|Зимбабве|Zimbabwe
"""

# Дополнительные разговорные написания -> ISO-2
_COUNTRY_ALIASES = {
    "англия": "GB", "британия": "GB", "великобритания": "GB", "uk": "GB",
    "эмираты": "AE", "дубай": "AE", "оаэ": "AE",
    "штаты": "US", "америка": "US", "usa": "US",
    "корея": "KR", "южная корея": "KR",
    "чехия": "CZ", "чешская республика": "CZ",
    "голландия": "NL", "нидерланды": "NL",
    "босния": "BA", "герцеговина": "BA",
    "македония": "MK",
    "молдавия": "MD", "белоруссия": "BY",
    "спаниа": "ES", "espana": "ES", "españa": "ES",
    "турция": "TR", "turkey": "TR",
    "грузия": "GE", "georgia": "GE",
    "тайланд": "TH", "таиланд": "TH",
    "вьетнам": "VN", "въетнам": "VN",
    "доминикана": "DO",
    "словакия": "SK", "slovensko": "SK",
    "австрия": "AT", "rakusko": "AT", "rakúsko": "AT",
    "канары": "ES", "канарские острова": "ES",
}

# Разговорные названия городов/островов -> IATA. Применяются после городов,
# чтобы "Тенерифе" не улетало в "Испанию".
_CITY_ALIASES = {
    "майорка": "PMI", "мальорка": "PMI", "пальма": "PMI",
    "тенерифе": "TFS", "гран канария": "LPA", "лас пальмас": "LPA",
    "крит": "HER", "ираклион": "HER",
    "сицилия": "CTA", "сардиния": "CAG",
    "питер": "LED", "спб": "LED",
    "нью йорк": "NYC", "нью-йорк": "NYC",
    "стамбул": "IST", "анталия": "AYT", "анталья": "AYT",
    "мюнхен": "MUC", "кельн": "CGN",
    "рим": "ROM", "милан": "MIL",
}

# ---------------------------------------------------------------------------
# Города: IATA | русское имя | english | страна
# Компактный базовый набор; полный список подгружается с api.travelpayouts.com
# при первом запуске (кэшируется на диск) — см. _load_remote_cities().
# ---------------------------------------------------------------------------
_CITIES_RAW = """
BTS|Братислава|Bratislava|SK
KSC|Кошице|Kosice|SK
VIE|Вена|Vienna|AT
SZG|Зальцбург|Salzburg|AT
PRG|Прага|Prague|CZ
BRQ|Брно|Brno|CZ
BUD|Будапешт|Budapest|HU
DBV|Дубровник|Dubrovnik|HR
ZAG|Загреб|Zagreb|HR
SPU|Сплит|Split|HR
ZAD|Задар|Zadar|HR
PUY|Пула|Pula|HR
LJU|Любляна|Ljubljana|SI
WAW|Варшава|Warsaw|PL
KRK|Краков|Krakow|PL
GDN|Гданьск|Gdansk|PL
WRO|Вроцлав|Wroclaw|PL
POZ|Познань|Poznan|PL
KTW|Катовице|Katowice|PL
BER|Берлин|Berlin|DE
MUC|Мюнхен|Munich|DE
FRA|Франкфурт|Frankfurt|DE
HAM|Гамбург|Hamburg|DE
CGN|Кёльн|Cologne|DE
DUS|Дюссельдорф|Dusseldorf|DE
STR|Штутгарт|Stuttgart|DE
NUE|Нюрнберг|Nuremberg|DE
BCN|Барселона|Barcelona|ES
MAD|Мадрид|Madrid|ES
AGP|Малага|Malaga|ES
PMI|Пальма-де-Майорка|Palma de Mallorca|ES
ALC|Аликанте|Alicante|ES
VLC|Валенсия|Valencia|ES
SVQ|Севилья|Seville|ES
IBZ|Ибица|Ibiza|ES
TFS|Тенерифе|Tenerife|ES
LPA|Гран-Канария|Gran Canaria|ES
ACE|Лансароте|Lanzarote|ES
FUE|Фуэртевентура|Fuerteventura|ES
BIO|Бильбао|Bilbao|ES
SCQ|Сантьяго-де-Компостела|Santiago de Compostela|ES
ROM|Рим|Rome|IT
MIL|Милан|Milan|IT
BGY|Бергамо|Bergamo|IT
VCE|Венеция|Venice|IT
NAP|Неаполь|Naples|IT
FLR|Флоренция|Florence|IT
PSA|Пиза|Pisa|IT
BLQ|Болонья|Bologna|IT
CTA|Катания|Catania|IT
PMO|Палермо|Palermo|IT
BRI|Бари|Bari|IT
TRN|Турин|Turin|IT
CAG|Кальяри|Cagliari|IT
PAR|Париж|Paris|FR
NCE|Ницца|Nice|FR
LYS|Лион|Lyon|FR
MRS|Марсель|Marseille|FR
TLS|Тулуза|Toulouse|FR
BOD|Бордо|Bordeaux|FR
LIS|Лиссабон|Lisbon|PT
OPO|Порту|Porto|PT
FAO|Фару|Faro|PT
FNC|Мадейра|Funchal|PT
LON|Лондон|London|GB
MAN|Манчестер|Manchester|GB
EDI|Эдинбург|Edinburgh|GB
BHX|Бирмингем|Birmingham|GB
GLA|Глазго|Glasgow|GB
DUB|Дублин|Dublin|IE
ORK|Корк|Cork|IE
AMS|Амстердам|Amsterdam|NL
EIN|Эйндховен|Eindhoven|NL
BRU|Брюссель|Brussels|BE
CRL|Шарлеруа|Charleroi|BE
CPH|Копенгаген|Copenhagen|DK
OSL|Осло|Oslo|NO
BGO|Берген|Bergen|NO
STO|Стокгольм|Stockholm|SE
GOT|Гётеборг|Gothenburg|SE
HEL|Хельсинки|Helsinki|FI
REK|Рейкьявик|Reykjavik|IS
RIX|Рига|Riga|LV
TLL|Таллин|Tallinn|EE
VNO|Вильнюс|Vilnius|LT
KUN|Каунас|Kaunas|LT
ATH|Афины|Athens|GR
SKG|Салоники|Thessaloniki|GR
HER|Ираклион|Heraklion|GR
CHQ|Ханья|Chania|GR
RHO|Родос|Rhodes|GR
CFU|Корфу|Corfu|GR
JMK|Миконос|Mykonos|GR
JTR|Санторини|Santorini|GR
IST|Стамбул|Istanbul|TR
AYT|Анталья|Antalya|TR
ADB|Измир|Izmir|TR
ESB|Анкара|Ankara|TR
DLM|Даламан|Dalaman|TR
BOJ|Бургас|Burgas|BG
VAR|Варна|Varna|BG
SOF|София|Sofia|BG
OTP|Бухарест|Bucharest|RO
CLJ|Клуж|Cluj|RO
TSR|Тимишоара|Timisoara|RO
BEG|Белград|Belgrade|RS
INI|Ниш|Nis|RS
TGD|Подгорица|Podgorica|ME
TIV|Тиват|Tivat|ME
TIA|Тирана|Tirana|AL
SJJ|Сараево|Sarajevo|BA
SKP|Скопье|Skopje|MK
PRN|Приштина|Pristina|XK
KBP|Киев|Kyiv|UA
LWO|Львов|Lviv|UA
TBS|Тбилиси|Tbilisi|GE
BUS|Батуми|Batumi|GE
EVN|Ереван|Yerevan|AM
GYD|Баку|Baku|AZ
TLV|Тель-Авив|Tel Aviv|IL
AMM|Амман|Amman|JO
CAI|Каир|Cairo|EG
HRG|Хургада|Hurghada|EG
SSH|Шарм-эль-Шейх|Sharm el-Sheikh|EG
RAK|Марракеш|Marrakesh|MA
CMN|Касабланка|Casablanca|MA
AGA|Агадир|Agadir|MA
TUN|Тунис|Tunis|TN
DXB|Дубай|Dubai|AE
AUH|Абу-Даби|Abu Dhabi|AE
DOH|Доха|Doha|QA
BKK|Бангкок|Bangkok|TH
HKT|Пхукет|Phuket|TH
USM|Самуи|Koh Samui|TH
CNX|Чиангмай|Chiang Mai|TH
SGN|Хошимин|Ho Chi Minh City|VN
HAN|Ханой|Hanoi|VN
DAD|Дананг|Da Nang|VN
DPS|Бали|Bali|ID
SIN|Сингапур|Singapore|SG
KUL|Куала-Лумпур|Kuala Lumpur|MY
TYO|Токио|Tokyo|JP
OSA|Осака|Osaka|JP
SEL|Сеул|Seoul|KR
PEK|Пекин|Beijing|CN
SHA|Шанхай|Shanghai|CN
HKG|Гонконг|Hong Kong|HK
DEL|Дели|Delhi|IN
BOM|Мумбаи|Mumbai|IN
GOI|Гоа|Goa|IN
MLE|Мале|Male|MV
CMB|Коломбо|Colombo|LK
NYC|Нью-Йорк|New York|US
LAX|Лос-Анджелес|Los Angeles|US
MIA|Майами|Miami|US
CHI|Чикаго|Chicago|US
SFO|Сан-Франциско|San Francisco|US
LAS|Лас-Вегас|Las Vegas|US
BOS|Бостон|Boston|US
WAS|Вашингтон|Washington|US
YTO|Торонто|Toronto|CA
YMQ|Монреаль|Montreal|CA
MEX|Мехико|Mexico City|MX
CUN|Канкун|Cancun|MX
HAV|Гавана|Havana|CU
PUJ|Пунта-Кана|Punta Cana|DO
RIO|Рио-де-Жанейро|Rio de Janeiro|BR
SAO|Сан-Паулу|Sao Paulo|BR
BUE|Буэнос-Айрес|Buenos Aires|AR
LIM|Лима|Lima|PE
BOG|Богота|Bogota|CO
SCL|Сантьяго|Santiago|CL
CPT|Кейптаун|Cape Town|ZA
JNB|Йоханнесбург|Johannesburg|ZA
NBO|Найроби|Nairobi|KE
ZNZ|Занзибар|Zanzibar|TZ
MRU|Маврикий|Mauritius|MU
SEZ|Сейшелы|Seychelles|SC
SYD|Сидней|Sydney|AU
MEL|Мельбурн|Melbourne|AU
AKL|Окленд|Auckland|NZ
MOW|Москва|Moscow|RU
LED|Санкт-Петербург|Saint Petersburg|RU
ALA|Алматы|Almaty|KZ
TSE|Астана|Astana|KZ
TAS|Ташкент|Tashkent|UZ
"""

_CITIES_URL = "https://api.travelpayouts.com/data/ru/cities.json"


def _norm(text: str) -> str:
    """Нормализация: нижний регистр, ё->е, без диакритики и лишних символов."""
    text = text.strip().lower().replace("ё", "е")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s'-]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _stem(word: str) -> str:
    """Грубый стемминг русских окончаний, чтобы ловить любые падежи."""
    w = _norm(word)
    for suffix in ("ию", "ии", "ей", "ью", "ям", "ах", "ов", "ы", "и", "у", "е", "а", "о", "ю", "я"):
        if len(w) > 4 and w.endswith(suffix):
            return w[: -len(suffix)]
    return w


class _Index:
    """Индекс "строка -> Place" с нечётким поиском."""

    def __init__(self) -> None:
        self.by_key: dict[str, Place] = {}
        self.by_stem: dict[str, Place] = {}
        self.countries: dict[str, Place] = {}
        self.cities: dict[str, Place] = {}
        self.cities_by_country: dict[str, list[Place]] = {}

    def add(self, place: Place, keys: Iterable[str]) -> None:
        target = self.countries if place.kind == "country" else self.cities
        target.setdefault(place.code, place)
        if place.kind == "city":
            self.cities_by_country.setdefault(place.country_code, []).append(place)
        for key in keys:
            key_n = _norm(key)
            if not key_n:
                continue
            self.by_key.setdefault(key_n, place)
            self.by_stem.setdefault(_stem(key_n), place)


_INDEX = _Index()


def _build_index() -> None:
    for line in _COUNTRIES_RAW.strip().splitlines():
        code, ru_nom, ru_acc, en = line.split("|")
        place = Place("country", code, ru_nom, code)
        _INDEX.add(place, (code, ru_nom, ru_acc, en))

    for alias, code in _COUNTRY_ALIASES.items():
        place = _INDEX.countries.get(code)
        if place:
            _INDEX.by_key.setdefault(_norm(alias), place)
            _INDEX.by_stem.setdefault(_stem(alias), place)

    for line in _CITIES_RAW.strip().splitlines():
        iata, ru, en, country = line.split("|")
        place = Place("city", iata, ru, country)
        _INDEX.add(place, (iata, ru, en))

    # города перекрывают одноимённые «страновые» алиасы
    for alias, iata in _CITY_ALIASES.items():
        place = _INDEX.cities.get(iata)
        if place:
            _INDEX.by_key[_norm(alias)] = place
            _INDEX.by_stem[_stem(alias)] = place


_build_index()


def _load_remote_cities(cache: Path) -> None:
    """Подтягивает полный справочник городов (необязательно, но полезно)."""
    try:
        if cache.exists():
            raw = json.loads(cache.read_text("utf-8"))
        else:
            resp = httpx.get(_CITIES_URL, timeout=30.0, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.json()
            cache.write_text(json.dumps(raw, ensure_ascii=False), "utf-8")
    except Exception:
        return

    for item in raw:
        code = (item.get("code") or "").upper()
        country = (item.get("country_code") or "").upper()
        name = item.get("name") or ""
        if len(code) != 3 or len(country) != 2 or not name:
            continue
        if code in _INDEX.cities:
            continue
        place = Place("city", code, name, country)
        keys = [code, name]
        en = (item.get("name_translations") or {}).get("en")
        if en:
            keys.append(en)
        _INDEX.add(place, keys)


def load_extra_data() -> None:
    config.ensure_dirs()
    _load_remote_cities(config.DATA_DIR / "cities.json")


def resolve(text: str) -> Place | None:
    """Пытается понять, какое место имел в виду пользователь."""
    query = _norm(text)
    if not query:
        return None

    # выкидываем предлоги
    query = re.sub(r"^(в|во|на|до|к|to|in)\s+", "", query)

    if query.upper() in _INDEX.countries and len(query) == 2:
        return _INDEX.countries[query.upper()]
    if query.upper() in _INDEX.cities and len(query) == 3:
        return _INDEX.cities[query.upper()]

    if query in _INDEX.by_key:
        return _INDEX.by_key[query]

    stem = _stem(query)
    if stem in _INDEX.by_stem:
        return _INDEX.by_stem[stem]

    # нечёткое совпадение — на случай опечаток
    candidates = difflib.get_close_matches(query, _INDEX.by_key.keys(), n=1, cutoff=0.86)
    if candidates:
        return _INDEX.by_key[candidates[0]]
    candidates = difflib.get_close_matches(stem, _INDEX.by_stem.keys(), n=1, cutoff=0.86)
    if candidates:
        return _INDEX.by_stem[candidates[0]]
    return None


def cities_in_country(country_code: str, limit: int = 20) -> list[Place]:
    """Города страны из справочника (для опроса Aviasales по направлениям)."""
    return _INDEX.cities_by_country.get(country_code.upper(), [])[:limit]


def city_name(iata: str) -> str:
    place = _INDEX.cities.get(iata.upper())
    return place.name if place else iata.upper()


def country_name(code: str) -> str:
    place = _INDEX.countries.get(code.upper())
    return place.name if place else code.upper()


def country_of(iata: str) -> str:
    place = _INDEX.cities.get(iata.upper())
    return place.country_code if place else ""
